from fastapi.testclient import TestClient

from api import config, sessions, users
from api.main import app
from api.tests.test_jobs import requires_db
from api.tests.test_users import _delete_user, _run, _unique_email

client = TestClient(app)


def _mock_no_users(monkeypatch):
    async def _no_users():
        return False

    monkeypatch.setattr(sessions, "any_user_exists", _no_users)


def _mock_has_users(monkeypatch):
    async def _has_users():
        return True

    monkeypatch.setattr(sessions, "any_user_exists", _has_users)


# Every test below wraps its whole body - setup, the synchronous TestClient
# calls, and cleanup alike - in exactly one _run()/asyncio.run() call, same
# discipline as test_users.py/test_sessions.py/test_schedules.py. An earlier
# version of this file called _run() separately for setup and for teardown
# around the (synchronous) TestClient calls in between - two pool-open/close
# cycles per test instead of one - and reproduced a real
# TooManyConnectionsError against the live Postgres container once combined
# with the rest of the ~360-test suite, the same failure mode already known
# from test_schedules.py.


@requires_db
def test_register_bootstraps_first_account(monkeypatch):
    _mock_no_users(monkeypatch)
    email = _unique_email()

    async def _test():
        try:
            response = client.post("/auth/register", json={"email": email, "password": "correct-horse-battery"})
            assert response.status_code == 200
            assert response.json()["email"] == email
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_register_requires_auth_once_a_user_exists(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    _mock_has_users(monkeypatch)

    async def _test():
        response = client.post(
            "/auth/register", json={"email": _unique_email(), "password": "correct-horse-battery"}
        )
        assert response.status_code == 401

    _run(_test())


@requires_db
def test_register_succeeds_with_valid_api_key_once_a_user_exists(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    _mock_has_users(monkeypatch)
    email = _unique_email()

    async def _test():
        try:
            response = client.post(
                "/auth/register",
                json={"email": email, "password": "correct-horse-battery"},
                headers={"X-API-Key": "secret-123"},
            )
            assert response.status_code == 200
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_register_rejects_invalid_input_with_400(monkeypatch):
    _mock_no_users(monkeypatch)

    async def _test():
        response = client.post("/auth/register", json={"email": "not-an-email", "password": "correct-horse-battery"})
        assert response.status_code == 400

    _run(_test())


@requires_db
def test_login_sets_cookie_and_grants_access(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    email = _unique_email()

    async def _test():
        await users.create_user(email, "correct-horse-battery")
        try:
            login_resp = client.post("/auth/login", json={"email": email, "password": "correct-horse-battery"})
            assert login_resp.status_code == 200
            assert login_resp.json()["email"] == email
            session_cookie = login_resp.cookies.get("argus_session")
            assert session_cookie

            _mock_has_users(monkeypatch)
            scans_resp = client.get("/scans", cookies={"argus_session": session_cookie})
            assert scans_resp.status_code == 200
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_login_wrong_password_and_unknown_email_give_identical_response():
    email = _unique_email()

    async def _test():
        await users.create_user(email, "correct-horse-battery")
        try:
            wrong_password = client.post("/auth/login", json={"email": email, "password": "totally-wrong"})
            unknown_email = client.post("/auth/login", json={"email": _unique_email(), "password": "irrelevant"})
            assert wrong_password.status_code == unknown_email.status_code == 401
            assert (
                wrong_password.json()["detail"] == unknown_email.json()["detail"] == "Invalid email or password"
            )
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_logout_invalidates_the_session(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    email = _unique_email()

    async def _test():
        await users.create_user(email, "correct-horse-battery")
        try:
            login_resp = client.post("/auth/login", json={"email": email, "password": "correct-horse-battery"})
            session_cookie = login_resp.cookies.get("argus_session")

            _mock_has_users(monkeypatch)
            assert client.get("/scans", cookies={"argus_session": session_cookie}).status_code == 200

            logout_resp = client.post("/auth/logout", cookies={"argus_session": session_cookie})
            assert logout_resp.status_code == 200

            assert client.get("/scans", cookies={"argus_session": session_cookie}).status_code == 401
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_logout_is_a_no_op_without_a_cookie():
    response = client.post("/auth/logout")
    assert response.status_code == 200


@requires_db
def test_me_reports_open_when_no_users_exist(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    _mock_no_users(monkeypatch)
    response = client.get("/auth/me")
    assert response.status_code == 200
    assert response.json() == {"email": None, "auth_method": "open"}


@requires_db
def test_me_reports_api_key_when_authenticated_via_shared_key(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    _mock_has_users(monkeypatch)
    response = client.get("/auth/me", headers={"X-API-Key": "secret-123"})
    assert response.status_code == 200
    assert response.json() == {"email": None, "auth_method": "api_key"}


@requires_db
def test_me_reports_session_when_logged_in(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    email = _unique_email()

    async def _test():
        await users.create_user(email, "correct-horse-battery")
        try:
            login_resp = client.post("/auth/login", json={"email": email, "password": "correct-horse-battery"})
            session_cookie = login_resp.cookies.get("argus_session")

            response = client.get("/auth/me", cookies={"argus_session": session_cookie})
            assert response.status_code == 200
            assert response.json() == {"email": email, "auth_method": "session"}
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_me_401s_when_auth_is_required_and_absent(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    _mock_has_users(monkeypatch)
    response = client.get("/auth/me")
    assert response.status_code == 401
