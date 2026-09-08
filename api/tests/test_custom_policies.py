import uuid

from fastapi.testclient import TestClient

from api.main import app
from api.tests.test_jobs import requires_db
from api.tests.test_keycloak_auth import _admin_token, _bearer, _viewer_token, requires_keycloak
from api.tests.test_scan_async import _poll_job, requires_worker

client = TestClient(app)


def _unique_name() -> str:
    return f"test-policy-{uuid.uuid4().hex[:12]}"


@requires_db
@requires_keycloak
def test_create_list_update_delete_round_trip():
    name = _unique_name()
    create_resp = client.post(
        "/policies", json={"name": name, "tiers": {"CNIC": "public"}}, headers=_bearer(_admin_token())
    )
    assert create_resp.status_code == 200
    body = create_resp.json()
    assert body["name"] == name
    assert body["tiers"] == {"CNIC": "public"}
    policy_id = body["id"]

    list_resp = client.get("/policies", headers=_bearer(_admin_token()))
    assert list_resp.status_code == 200
    assert any(p["id"] == policy_id for p in list_resp.json()["policies"])

    update_resp = client.patch(
        f"/policies/{policy_id}", json={"tiers": {"CNIC": "restricted"}}, headers=_bearer(_admin_token())
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["tiers"] == {"CNIC": "restricted"}

    delete_resp = client.delete(f"/policies/{policy_id}", headers=_bearer(_admin_token()))
    assert delete_resp.status_code == 200
    assert delete_resp.json() == {"deleted": True, "id": policy_id}

    delete_again = client.delete(f"/policies/{policy_id}", headers=_bearer(_admin_token()))
    assert delete_again.status_code == 404


@requires_db
@requires_keycloak
def test_reserved_name_is_rejected():
    resp = client.post("/policies", json={"name": "banking", "tiers": {}}, headers=_bearer(_admin_token()))
    assert resp.status_code == 400
    assert "built-in" in resp.json()["detail"]


@requires_db
@requires_keycloak
def test_unknown_detector_type_is_rejected():
    resp = client.post(
        "/policies",
        json={"name": _unique_name(), "tiers": {"NOT_A_REAL_DETECTOR": "public"}},
        headers=_bearer(_admin_token()),
    )
    assert resp.status_code == 400
    assert "Unknown detector type" in resp.json()["detail"]


@requires_db
@requires_keycloak
def test_invalid_tier_value_is_rejected():
    resp = client.post(
        "/policies",
        json={"name": _unique_name(), "tiers": {"CNIC": "super-secret"}},
        headers=_bearer(_admin_token()),
    )
    assert resp.status_code == 400
    assert "Invalid tier" in resp.json()["detail"]


@requires_db
@requires_keycloak
def test_detector_types_endpoint_lists_known_detectors():
    resp = client.get("/policies/detector-types", headers=_bearer(_admin_token()))
    assert resp.status_code == 200
    types = resp.json()["detector_types"]
    assert "CNIC" in types
    assert "MOBILE_PK" in types


def test_policy_packs_endpoint_lists_every_shipped_pack():
    # No @requires_db/@requires_keycloak - GET /policies/packs reads
    # policies/*.yaml directly, no DB or Keycloak involved.
    resp = client.get("/policies/packs")
    assert resp.status_code == 200
    packs = {p["name"]: p for p in resp.json()["packs"]}
    for name in ("default", "banking", "telecom", "government", "healthcare", "eu-gdpr", "uae-pdpl"):
        assert name in packs
        assert len(packs[name]["description"]) > 0
        assert packs[name]["tiers"]["CNIC"] in ("public", "internal", "confidential", "restricted")


@requires_db
@requires_keycloak
def test_scan_with_custom_policy_applies_its_tiers_and_falls_back_to_default():
    # Public-izes CNIC (default.yaml says restricted) but says nothing about
    # MOBILE_PK - that one should fall back to default.yaml's own value
    # (internal), not become maximally restrictive just because it's unlisted.
    name = _unique_name()
    client.post("/policies", json={"name": name, "tiers": {"CNIC": "public"}}, headers=_bearer(_admin_token()))

    resp = client.post(
        f"/scan?policy={name}",
        json={"text": "My CNIC is 42101-1234567-1 and my number is 0300-1234567."},
        headers=_bearer(_admin_token()),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["policy"] == name
    cnic = next(m for m in body["matches"] if m["type"] == "CNIC")
    mobile = next(m for m in body["matches"] if m["type"] == "MOBILE_PK")
    assert cnic["sensitivity"] == "public"
    assert mobile["sensitivity"] == "internal"


@requires_db
@requires_worker
@requires_keycloak
def test_custom_policy_applies_through_the_async_path_too():
    name = _unique_name()
    client.post("/policies", json={"name": name, "tiers": {"CNIC": "public"}}, headers=_bearer(_admin_token()))

    resp = client.post(
        f"/scan/file/async?policy={name}",
        files={"file": ("notes.txt", b"My CNIC is 42101-1234567-1.", "text/plain")},
    )
    assert resp.status_code == 200
    job_id = resp.json()["job_id"]

    body = _poll_job(job_id)
    assert body["status"] == "success"
    cnic = next(m for m in body["result"]["matches"] if m["type"] == "CNIC")
    assert cnic["sensitivity"] == "public"


@requires_keycloak
def test_unknown_policy_name_is_rejected():
    resp = client.post(
        "/scan?policy=definitely-not-a-real-policy",
        json={"text": "hello"},
        headers=_bearer(_admin_token()),
    )
    assert resp.status_code == 400
    assert "Unknown policy pack" in resp.json()["detail"]


@requires_keycloak
def test_viewer_token_gets_403_on_writes_but_can_still_list():
    headers = _bearer(_viewer_token())
    assert client.post("/policies", json={"name": _unique_name(), "tiers": {}}, headers=headers).status_code == 403
    assert client.patch(f"/policies/{uuid.uuid4()}", json={"name": "x"}, headers=headers).status_code == 403
    assert client.delete(f"/policies/{uuid.uuid4()}", headers=headers).status_code == 403
    assert client.get("/policies", headers=headers).status_code == 200
