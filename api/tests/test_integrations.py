import uuid

from fastapi.testclient import TestClient

from api.main import app
from api.tests.test_jobs import requires_db
from api.tests.test_keycloak_auth import _admin_token, _bearer, _viewer_token, requires_keycloak

client = TestClient(app)


def _unique_name() -> str:
    return f"TEST_INTEGRATION_{uuid.uuid4().hex[:12]}"


@requires_db
@requires_keycloak
def test_create_returns_a_usable_key_exactly_once():
    resp = client.post("/integrations", json={"name": _unique_name()}, headers=_bearer(_admin_token()))
    assert resp.status_code == 200
    body = resp.json()
    assert body["api_key"].startswith("argus_")
    assert body["revoked"] is False
    assert body["last_used_at"] is None


@requires_db
@requires_keycloak
def test_list_never_includes_a_key_or_hash():
    client.post("/integrations", json={"name": _unique_name()}, headers=_bearer(_admin_token()))
    resp = client.get("/integrations", headers=_bearer(_admin_token()))
    assert resp.status_code == 200
    for row in resp.json()["integrations"]:
        assert "api_key" not in row
        assert "key_hash" not in row


@requires_db
@requires_keycloak
def test_integration_key_authenticates_post_scan_and_records_triggered_by():
    name = _unique_name()
    created = client.post("/integrations", json={"name": name}, headers=_bearer(_admin_token())).json()
    api_key = created["api_key"]

    scan_resp = client.post("/scan", json={"text": "nothing sensitive here"}, headers={"X-API-Key": api_key})
    assert scan_resp.status_code == 200
    scan_id = scan_resp.json()["scan_id"]

    detail = client.get(f"/scans/{scan_id}")
    assert detail.status_code == 200
    assert detail.json()["triggered_by"] == name


@requires_db
@requires_keycloak
def test_revoked_key_is_rejected_on_its_next_use():
    created = client.post(
        "/integrations", json={"name": _unique_name()}, headers=_bearer(_admin_token())
    ).json()
    api_key = created["api_key"]
    integration_id = created["id"]

    revoke_resp = client.delete(f"/integrations/{integration_id}", headers=_bearer(_admin_token()))
    assert revoke_resp.status_code == 200
    assert revoke_resp.json() == {"revoked": True, "id": integration_id}

    scan_resp = client.post("/scan", json={"text": "hello"}, headers={"X-API-Key": api_key})
    assert scan_resp.status_code == 401


@requires_db
@requires_keycloak
def test_revoking_an_already_revoked_integration_404s():
    created = client.post(
        "/integrations", json={"name": _unique_name()}, headers=_bearer(_admin_token())
    ).json()
    integration_id = created["id"]
    client.delete(f"/integrations/{integration_id}", headers=_bearer(_admin_token()))

    second_revoke = client.delete(f"/integrations/{integration_id}", headers=_bearer(_admin_token()))
    assert second_revoke.status_code == 404


@requires_keycloak
def test_viewer_token_is_rejected_with_403_on_every_integrations_endpoint():
    headers = _bearer(_viewer_token())
    assert client.post("/integrations", json={"name": _unique_name()}, headers=headers).status_code == 403
    assert client.get("/integrations", headers=headers).status_code == 403
    assert client.delete(f"/integrations/{uuid.uuid4()}", headers=headers).status_code == 403


@requires_db
def test_shared_api_key_still_authenticates_integrations_endpoints(monkeypatch):
    from api import config

    monkeypatch.setattr(config, "API_KEY", "test-shared-key")
    headers = {"X-API-Key": "test-shared-key"}
    resp = client.post("/integrations", json={"name": _unique_name()}, headers=headers)
    assert resp.status_code == 200


@requires_db
def test_garbage_key_does_not_authenticate_integrations_endpoints(monkeypatch):
    # A non-matching X-API-Key still reaches integrations.resolve_key's DB
    # lookup (only skipped when no key is presented at all) before falling
    # through to "no match" - requires_db since this path always touches
    # Postgres, even for a key that turns out not to exist.
    from api import config

    monkeypatch.setattr(config, "API_KEY", "test-shared-key")
    resp = client.post(
        "/integrations", json={"name": _unique_name()}, headers={"X-API-Key": "not-a-real-key"}
    )
    assert resp.status_code == 401
