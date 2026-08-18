import logging
import uuid
from typing import Any, Dict, Optional

import asyncpg

from api.db import get_pool

logger = logging.getLogger("argus.sessions")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
)
"""
_CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions (expires_at)"

_schema_ready = False

# How long a session lasts before needing a fresh login - short by default,
# long if "keep me signed in" was checked at login time.
DEFAULT_SESSION_HOURS = 12
REMEMBER_ME_DAYS = 30

# Cached rather than queried on every request: without this, every request in
# the default (API_KEY-unset) config - today's default, and what the entire
# existing test suite runs under - would cost one extra `SELECT EXISTS` each,
# since neither a session cookie nor an API key would ever short-circuit the
# check first. Once the first real account is ever created, this collapses to
# zero extra queries forever (require_auth's cookie check short-circuits
# before this is even consulted). Deliberately process-local, not itself
# persisted - a fresh process re-derives it once, cheaply, from Postgres on
# first use.
_any_user_exists = False


def mark_user_created() -> None:
    """Called by users.create_user() right after a successful insert - avoids
    a redundant re-query of something the caller already just confirmed."""
    global _any_user_exists
    _any_user_exists = True


async def any_user_exists() -> bool:
    global _any_user_exists
    if _any_user_exists:
        return True

    # Imported here, not at module load, to break the users.py <-> sessions.py
    # circular import (users.create_user calls sessions.mark_user_created()).
    from api import users

    pool = await get_pool()
    async with pool.acquire() as conn:
        await users._ensure_schema(conn)
        exists = await conn.fetchval("SELECT EXISTS (SELECT 1 FROM users)")
    if exists:
        _any_user_exists = True
    return bool(exists)


async def _ensure_schema(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    global _schema_ready
    if _schema_ready:
        return
    await conn.execute(_CREATE_TABLE_SQL)
    await conn.execute(_CREATE_INDEX_SQL)
    _schema_ready = True


async def _delete_expired(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    """Opportunistic cleanup on write, same idiom as history._delete_expired -
    no separate scheduled job, a cleanup failure is logged and swallowed since
    it must never block the login it's piggybacking on."""
    await conn.execute("DELETE FROM sessions WHERE expires_at < now()")


async def create_session(user_id: str, remember_me: bool) -> str:
    session_id = uuid.uuid4()
    hours = REMEMBER_ME_DAYS * 24 if remember_me else DEFAULT_SESSION_HOURS

    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        try:
            await _delete_expired(conn)
        except Exception:
            logger.exception("Could not delete expired sessions")

        await conn.execute(
            "INSERT INTO sessions (id, user_id, expires_at) VALUES ($1, $2, now() + make_interval(hours => $3))",
            session_id,
            uuid.UUID(user_id),
            hours,
        )
    return str(session_id)


async def get_user_for_session(session_id: str) -> Optional[Dict[str, Any]]:
    """Returns the owning user's public-safe fields (no password_hash), or
    None if the cookie value isn't a real session, has expired, or its user
    no longer exists (no FK - see api/schedules.py's dsn_encrypted comment for
    this project's established "no FK, an unresolvable reference is fine"
    convention; here it just means the session silently stops working)."""
    try:
        session_uuid = uuid.UUID(session_id)
    except ValueError:
        return None

    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            """
            SELECT u.id, u.email, u.created_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.id = $1 AND s.expires_at > now()
            """,
            session_uuid,
        )
    if row is None:
        return None
    data = dict(row)
    data["id"] = str(data["id"])
    data["created_at"] = data["created_at"].isoformat()
    return data


async def delete_session(session_id: str) -> None:
    try:
        session_uuid = uuid.UUID(session_id)
    except ValueError:
        return

    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        await conn.execute("DELETE FROM sessions WHERE id = $1", session_uuid)
