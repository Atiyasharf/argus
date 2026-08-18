import pytest

from api import sessions


@pytest.fixture(autouse=True)
def _reset_any_user_exists_cache():
    """sessions._any_user_exists is a deliberate process-lifetime cache (see
    api/sessions.py) - once real, meant to stay True forever after the first
    account is created, even if that account is later deleted. That's correct
    in production, but wrong across a pytest run: this project's ~17
    pre-existing api/tests/ files never authenticate at all, relying on the
    "no user has ever been created" bootstrap path in require_auth to reach
    every endpoint unauthenticated - once any single test anywhere in the
    session creates a real user (as api/tests/test_users.py and
    api/tests/test_auth_endpoints.py legitimately do), the cache would
    otherwise stay True for every test that runs afterward, regardless of
    whether that user was cleaned up. Resetting it before each test makes
    every test's view of "has an account ever existed" depend only on real,
    current Postgres state (or an explicit monkeypatch), not on unrelated
    tests that happened to run earlier in the same process.
    """
    sessions._any_user_exists = False
    yield
