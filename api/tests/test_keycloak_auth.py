import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from api import config
from api.main import app
from api.tests.test_jobs import requires_db

client = TestClient(app)

# Real infra, not a mocked JWT/JWKS - matches this project's established
# testing philosophy of verifying against the actual running container
# rather than a stand-in (real Postgres/Redis/Celery worker elsewhere in this
# suite). Requires deploy/docker-compose.dev.yml's `keycloak` service, which
# seeds the `argus` realm's two dev/test users from
# deploy/keycloak/argus-realm.json.
TOKEN_URL = f"{config.KEYCLOAK_URL}/realms/{config.KEYCLOAK_REALM}/protocol/openid-connect/token"


def _keycloak_available() -> bool:
    try:
        response = httpx.get(
            f"{config.KEYCLOAK_URL}/realms/{config.KEYCLOAK_REALM}/.well-known/openid-configuration",
            timeout=2,
        )
        return response.status_code == 200
    except Exception:
        return False


requires_keycloak = pytest.mark.skipif(
    not _keycloak_available(),
    reason=f"Keycloak not reachable at {config.KEYCLOAK_URL}; start deploy/docker-compose.dev.yml",
)


def _get_token(username: str, password: str) -> str:
    response = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "password",
            "client_id": config.KEYCLOAK_CLIENT_ID,
            "username": username,
            "password": password,
        },
        timeout=5,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def _admin_token() -> str:
    return _get_token("admin@argus.test", "admin-dev-password")


def _viewer_token() -> str:
    return _get_token("viewer@argus.test", "viewer-dev-password")


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@requires_keycloak
def test_admin_token_is_accepted_on_post_scan():
    response = client.post("/scan", json={"text": "hello"}, headers=_bearer(_admin_token()))
    assert response.status_code == 200


@requires_keycloak
def test_viewer_token_is_rejected_on_post_scan_with_403():
    response = client.post("/scan", json={"text": "hello"}, headers=_bearer(_viewer_token()))
    assert response.status_code == 403
    assert "admin" in response.json()["detail"]


def test_no_credential_at_all_is_rejected_with_401(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    response = client.post("/scan", json={"text": "hello"})
    assert response.status_code == 401


@requires_keycloak
def test_malformed_token_is_rejected_with_401():
    token = _admin_token()
    # Flips the signature without touching the header/payload structure -
    # still looks like a JWT, just one that can't verify.
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    response = client.post("/scan", json={"text": "hello"}, headers=_bearer(tampered))
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or expired token"


@requires_keycloak
def test_garbage_bearer_token_is_rejected_with_401():
    response = client.post("/scan", json={"text": "hello"}, headers=_bearer("not-a-jwt-at-all"))
    assert response.status_code == 401


@requires_db
@requires_keycloak
def test_triggered_by_records_the_keycloak_users_email():
    response = client.post(
        "/scan", json={"text": f"marker-{uuid.uuid4().hex[:8]} nothing sensitive"}, headers=_bearer(_admin_token())
    )
    assert response.status_code == 200
    scan_id = response.json()["scan_id"]

    detail = client.get(f"/scans/{scan_id}", headers=_bearer(_admin_token()))
    # /scans/{id} is still on require_api_key (not yet migrated - see the
    # spec doc's Phase B) and open by default in this test environment, so no
    # auth is strictly required for this read; the Bearer header is harmless
    # either way.
    assert detail.status_code == 200
    assert detail.json()["triggered_by"] == "admin@argus.test"


@requires_db
def test_triggered_by_records_api_key_for_the_shared_key_path(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "test-key")
    response = client.post("/scan", json={"text": "nothing sensitive here"}, headers={"X-API-Key": "test-key"})
    assert response.status_code == 200
    scan_id = response.json()["scan_id"]

    detail = client.get(f"/scans/{scan_id}", headers={"X-API-Key": "test-key"})
    assert detail.status_code == 200
    assert detail.json()["triggered_by"] == "api-key"
