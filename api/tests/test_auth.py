from fastapi.testclient import TestClient

from api import config, sessions
from api.main import app
from api.tests.test_jobs import requires_db

client = TestClient(app)


# require_auth's third way in - "no user has ever been created on this
# deployment, so let the request through regardless" (see api/sessions.py's
# any_user_exists) - means a 401 is no longer guaranteed just from a missing/
# wrong API key the way it was under the old require_api_key-only check: if
# no real user exists, the request would pass anyway. Every test below that
# expects a 401 has to pin that state explicitly with these helpers instead
# of relying on the real `users` table's incidental contents, since other
# files in this suite create real users and permanently flip the process-wide
# cache (by design), making the real state depend on run order otherwise.
def _mock_no_users(monkeypatch):
    async def _no_users():
        return False

    monkeypatch.setattr(sessions, "any_user_exists", _no_users)


def _mock_has_users(monkeypatch):
    async def _has_users():
        return True

    monkeypatch.setattr(sessions, "any_user_exists", _has_users)


def test_no_api_key_configured_means_no_auth_required(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    _mock_no_users(monkeypatch)
    response = client.post("/scan", json={"text": "hello"})
    assert response.status_code == 200


def test_missing_header_is_rejected_when_api_key_configured(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    _mock_has_users(monkeypatch)
    response = client.post("/scan", json={"text": "hello"})
    assert response.status_code == 401
    # require_auth's failure message is deliberately generic ("Not
    # authenticated") rather than "Missing or invalid API key" - the old
    # message would be misleading now that a session cookie is an equally
    # valid way in, not just the API key.
    assert response.json()["detail"] == "Not authenticated"


def test_wrong_key_is_rejected(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    _mock_has_users(monkeypatch)
    response = client.post("/scan", json={"text": "hello"}, headers={"X-API-Key": "wrong"})
    assert response.status_code == 401


def test_correct_key_is_accepted(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    response = client.post("/scan", json={"text": "hello"}, headers={"X-API-Key": "secret-123"})
    assert response.status_code == 200


def test_health_never_requires_a_key(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    response = client.get("/health")
    assert response.status_code == 200


def test_get_endpoints_are_also_gated(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    _mock_has_users(monkeypatch)
    response = client.get("/scans")
    assert response.status_code == 401


def test_delete_endpoint_is_also_gated(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    _mock_has_users(monkeypatch)
    response = client.delete("/scans/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 401


# --- require_auth's addition: real login sessions, and the bootstrap rule
# that keeps a zero-user deployment (including every test above) exactly as
# open as it was before login existed.


@requires_db
def test_zero_users_still_means_no_auth_required(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    _mock_no_users(monkeypatch)
    response = client.get("/scans")
    assert response.status_code == 200


@requires_db
def test_once_a_user_exists_auth_is_required(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    _mock_has_users(monkeypatch)
    response = client.get("/scans")
    assert response.status_code == 401
    assert response.json()["detail"] == "Not authenticated"


@requires_db
def test_valid_session_cookie_satisfies_require_auth(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    _mock_has_users(monkeypatch)

    async def _valid_session(session_id):
        return {"id": "u1", "email": "person@example.com"} if session_id == "good-token" else None

    monkeypatch.setattr(sessions, "get_user_for_session", _valid_session)
    response = client.get("/scans", cookies={"argus_session": "good-token"})
    assert response.status_code == 200


@requires_db
def test_invalid_session_cookie_falls_through_to_401(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    _mock_has_users(monkeypatch)

    async def _no_such_session(session_id):
        return None

    monkeypatch.setattr(sessions, "get_user_for_session", _no_such_session)
    response = client.get("/scans", cookies={"argus_session": "bogus-token"})
    assert response.status_code == 401
