import re
import uuid
from typing import Any, Dict, Optional

import asyncpg
import bcrypt
from fastapi.concurrency import run_in_threadpool

from api.db import get_pool

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""

# Same per-database-not-per-connection reasoning as history._schema_ready / jobs._schema_ready.
_schema_ready = False

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MIN_PASSWORD_LENGTH = 8

# bcrypt of an arbitrary fixed string, computed once ahead of time (not at
# import time, which would pay bcrypt's ~100-300ms cost on every process
# start for no reason) - used by the login flow to run a real bcrypt
# comparison even when the email doesn't match any account, so a wrong-email
# request takes the same time as a wrong-password one. Without this, the
# *absence* of a bcrypt call would itself be a timing side channel revealing
# whether an email is registered - the same class of leak `require_api_key`
# already guards against via hmac.compare_digest, just on the timing axis
# instead of the byte-comparison axis.
DUMMY_PASSWORD_HASH = "$2b$12$rRQZomwMnoj0jtw2XwIWIuIDvZkHnB4Gi9hEMV6cz.rG1l1u5FF22"


class InvalidUser(ValueError):
    """Raised for any user-input problem (bad email, weak/oversized password,
    duplicate email) - the message is shown directly in the dashboard's
    login/register form."""


async def _ensure_schema(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    global _schema_ready
    if _schema_ready:
        return
    await conn.execute(_CREATE_TABLE_SQL)
    _schema_ready = True


def _validate_email(email: str) -> str:
    email = email.strip().lower()
    if not _EMAIL_PATTERN.match(email):
        raise InvalidUser("Enter a valid email address")
    return email


def _validate_password(password: str) -> None:
    if len(password) < _MIN_PASSWORD_LENGTH:
        raise InvalidUser(f"Password must be at least {_MIN_PASSWORD_LENGTH} characters")
    # bcrypt silently truncates (older versions) or errors (newer versions) past
    # 72 bytes - reject up front with a clear message instead of either behavior.
    if len(password.encode("utf-8")) > 72:
        raise InvalidUser("Password is too long (max 72 bytes)")


def hash_password(password: str) -> str:
    """Blocking/CPU-bound (~100-300ms) by design - bcrypt's whole point is to
    be slow. Only ever called via run_in_threadpool (see create_user below),
    the same fix already applied to the one blocking boto3 call in
    /scan/s3 - never called directly from an `async def` body."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Also blocking/CPU-bound - same run_in_threadpool requirement as
    hash_password (see authenticate_user below). Never raises on a malformed
    hash (e.g. DUMMY_PASSWORD_HASH compared against oversized input) -
    bcrypt.checkpw raises ValueError for some malformed inputs, which is
    treated as "doesn't match" rather than propagating, so a login attempt
    can never 500 based on attacker input."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        return False


def _row_to_dict(row: asyncpg.Record) -> Dict[str, Any]:
    data = dict(row)
    data["id"] = str(data["id"])
    data["created_at"] = data["created_at"].isoformat()
    return data


async def create_user(email: str, password: str) -> Dict[str, Any]:
    email = _validate_email(email)
    _validate_password(password)
    password_hash = await run_in_threadpool(hash_password, password)

    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        try:
            row = await conn.fetchrow(
                "INSERT INTO users (id, email, password_hash) VALUES ($1, $2, $3) "
                "RETURNING id, email, created_at",
                uuid.uuid4(),
                email,
                password_hash,
            )
        except asyncpg.UniqueViolationError:
            raise InvalidUser(f"An account with email {email!r} already exists")

    # Imported here, not at module load, to avoid a circular import - sessions.py
    # doesn't import users.py, so this direction is safe.
    from api import sessions

    sessions.mark_user_created()
    return _row_to_dict(row)


async def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    """Includes password_hash - internal use only (the login flow), never
    returned from an API response as-is."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            "SELECT id, email, password_hash, created_at FROM users WHERE email = $1",
            email.strip().lower(),
        )
        return _row_to_dict(row) if row else None


async def authenticate_user(email: str, password: str) -> Optional[Dict[str, Any]]:
    """Returns the user's public-safe fields on success, None on any failure -
    deliberately uniform for "no such email" and "wrong password" alike, so
    the login endpoint can't be used as a user-enumeration oracle by message
    or by response shape. Also runs a real bcrypt comparison even when the
    email doesn't match anything (against DUMMY_PASSWORD_HASH), so the two
    failure cases take the same amount of time too - not just the same
    response."""
    user = await get_user_by_email(email)
    if user is None:
        await run_in_threadpool(verify_password, password, DUMMY_PASSWORD_HASH)
        return None
    valid = await run_in_threadpool(verify_password, password, user["password_hash"])
    if not valid:
        return None
    return {"id": user["id"], "email": user["email"], "created_at": user["created_at"]}


async def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    """Public-safe shape (no password_hash) - used to resolve a session's
    owner for GET /auth/me."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            "SELECT id, email, created_at FROM users WHERE id = $1", uuid.UUID(user_id)
        )
        return _row_to_dict(row) if row else None
