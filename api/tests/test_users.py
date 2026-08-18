import asyncio
import uuid

from api import users
from api.db import get_pool
from api.tests.test_jobs import requires_db
from api.users import InvalidUser


def _run(coro):
    # Explicitly closes this loop's connection pool right after the test body
    # finishes - see test_schedules.py's _run for the TooManyConnectionsError
    # this avoids when a file adds several asyncio.run()-per-test loops/pools
    # on top of an already sizeable suite.
    async def _wrapped():
        try:
            return await coro
        finally:
            pool = await get_pool()
            await pool.close()

    return asyncio.run(_wrapped())


def _unique_email() -> str:
    return f"test-{uuid.uuid4().hex[:12]}@example.com"


async def _delete_user(email: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM users WHERE email = $1", email)


@requires_db
def test_create_and_authenticate_user():
    async def _test():
        email = _unique_email()
        created = await users.create_user(email, "correct-horse-battery")
        try:
            assert created["email"] == email
            assert "password_hash" not in created

            authenticated = await users.authenticate_user(email, "correct-horse-battery")
            assert authenticated is not None
            assert authenticated["email"] == email
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_authenticate_rejects_wrong_password():
    async def _test():
        email = _unique_email()
        await users.create_user(email, "correct-horse-battery")
        try:
            assert await users.authenticate_user(email, "wrong-password") is None
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_authenticate_rejects_unknown_email():
    async def _test():
        assert await users.authenticate_user(_unique_email(), "anything") is None

    _run(_test())


@requires_db
def test_create_user_rejects_invalid_email():
    async def _test():
        try:
            await users.create_user("not-an-email", "correct-horse-battery")
            assert False, "expected InvalidUser"
        except InvalidUser as exc:
            assert "valid email" in str(exc)

    _run(_test())


@requires_db
def test_create_user_rejects_short_password():
    async def _test():
        try:
            await users.create_user(_unique_email(), "short")
            assert False, "expected InvalidUser"
        except InvalidUser as exc:
            assert "at least" in str(exc)

    _run(_test())


@requires_db
def test_create_user_rejects_oversized_password():
    async def _test():
        try:
            await users.create_user(_unique_email(), "x" * 73)
            assert False, "expected InvalidUser"
        except InvalidUser as exc:
            assert "too long" in str(exc)

    _run(_test())


@requires_db
def test_create_user_rejects_duplicate_email():
    async def _test():
        email = _unique_email()
        await users.create_user(email, "correct-horse-battery")
        try:
            try:
                await users.create_user(email, "another-password")
                assert False, "expected InvalidUser"
            except InvalidUser as exc:
                assert "already exists" in str(exc)
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_email_is_normalized_to_lowercase_and_trimmed():
    async def _test():
        base = uuid.uuid4().hex[:12]
        created = await users.create_user(f"  Test-{base}@Example.com  ", "correct-horse-battery")
        try:
            assert created["email"] == f"test-{base}@example.com"
        finally:
            await _delete_user(created["email"])

    _run(_test())
