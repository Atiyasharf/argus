import asyncio
import uuid

from api import sessions, users
from api.db import get_pool
from api.tests.test_jobs import requires_db


def _run(coro):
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


async def _expire_session(session_id: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE sessions SET expires_at = now() - interval '1 minute' WHERE id = $1",
            uuid.UUID(session_id),
        )


@requires_db
def test_create_session_and_get_user_for_session():
    async def _test():
        email = _unique_email()
        user = await users.create_user(email, "correct-horse-battery")
        try:
            session_id = await sessions.create_session(user["id"], remember_me=False)
            found = await sessions.get_user_for_session(session_id)
            assert found is not None
            assert found["email"] == email
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_expired_session_is_rejected():
    async def _test():
        email = _unique_email()
        user = await users.create_user(email, "correct-horse-battery")
        try:
            session_id = await sessions.create_session(user["id"], remember_me=False)
            await _expire_session(session_id)
            assert await sessions.get_user_for_session(session_id) is None
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_delete_session_invalidates_it():
    async def _test():
        email = _unique_email()
        user = await users.create_user(email, "correct-horse-battery")
        try:
            session_id = await sessions.create_session(user["id"], remember_me=False)
            assert await sessions.get_user_for_session(session_id) is not None
            await sessions.delete_session(session_id)
            assert await sessions.get_user_for_session(session_id) is None
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_get_user_for_session_rejects_a_non_uuid_token():
    async def _test():
        assert await sessions.get_user_for_session("not-a-real-token") is None

    _run(_test())


@requires_db
def test_remember_me_produces_a_longer_lived_session():
    async def _test():
        email = _unique_email()
        user = await users.create_user(email, "correct-horse-battery")
        try:
            pool = await get_pool()
            short_id = await sessions.create_session(user["id"], remember_me=False)
            long_id = await sessions.create_session(user["id"], remember_me=True)
            async with pool.acquire() as conn:
                short_expiry = await conn.fetchval(
                    "SELECT expires_at FROM sessions WHERE id = $1", uuid.UUID(short_id)
                )
                long_expiry = await conn.fetchval(
                    "SELECT expires_at FROM sessions WHERE id = $1", uuid.UUID(long_id)
                )
            assert long_expiry > short_expiry
        finally:
            await _delete_user(email)

    _run(_test())


@requires_db
def test_mark_user_created_sets_the_cache_without_a_query(monkeypatch):
    async def _test():
        monkeypatch.setattr(sessions, "_any_user_exists", False)
        sessions.mark_user_created()
        assert sessions._any_user_exists is True
        assert await sessions.any_user_exists() is True

    _run(_test())


@requires_db
def test_any_user_exists_falls_back_to_a_real_query_when_uncached(monkeypatch):
    async def _test():
        # Resetting the cache means any_user_exists() must actually query
        # Postgres - creating a real user first guarantees a deterministic
        # "yes" regardless of what else is (or isn't) in the table.
        email = _unique_email()
        user = await users.create_user(email, "correct-horse-battery")
        try:
            monkeypatch.setattr(sessions, "_any_user_exists", False)
            assert await sessions.any_user_exists() is True
            # and the cache is now set, so a second call doesn't need to query again
            assert sessions._any_user_exists is True
        finally:
            await _delete_user(email)

    _run(_test())
