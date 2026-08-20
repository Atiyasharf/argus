import hashlib
import secrets
import uuid
from typing import Any, Dict, List, Optional

import asyncpg

from api.db import get_pool

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS integrations (
    id UUID PRIMARY KEY,
    name TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ
)
"""

# Same per-database-not-per-connection reasoning as history._schema_ready / schedules._schema_ready.
_schema_ready = False

# Columns safe to hand back from the API - never key_hash, and never the
# plaintext key itself, which only ever exists in create_integration's return
# value at the moment it's generated.
_PUBLIC_COLUMNS = "id, name, created_at, last_used_at, revoked_at"


class InvalidIntegration(ValueError):
    """Raised for user-input problems (empty name) - the message is shown
    directly in the dashboard's create-integration form."""


async def _ensure_schema(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    global _schema_ready
    if _schema_ready:
        return
    await conn.execute(_CREATE_TABLE_SQL)
    _schema_ready = True


def _row_to_dict(row: asyncpg.Record) -> Dict[str, Any]:
    data = dict(row)
    data["id"] = str(data["id"])
    data["revoked"] = data.pop("revoked_at") is not None
    for ts_field in ("created_at", "last_used_at"):
        if data.get(ts_field) is not None:
            data[ts_field] = data[ts_field].isoformat()
    return data


def _hash_key(key: str) -> str:
    # A high-entropy random token looked up by exact value, not a
    # human-chosen password needing stretching against guessing - a plain
    # fast cryptographic hash is the right tool here, not bcrypt/argon2.
    return hashlib.sha256(key.encode()).hexdigest()


async def create_integration(name: str) -> Dict[str, Any]:
    """Returns the row plus a one-time `api_key` field - the only place the
    plaintext key ever exists. It's never stored (only its hash is) and never
    retrievable again after this call returns."""
    if not name or not name.strip():
        raise InvalidIntegration("An integration needs a name")

    api_key = f"argus_{secrets.token_urlsafe(32)}"
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            f"""
            INSERT INTO integrations (id, name, key_hash)
            VALUES ($1, $2, $3)
            RETURNING {_PUBLIC_COLUMNS}
            """,
            uuid.uuid4(),
            name.strip(),
            _hash_key(api_key),
        )
        result = _row_to_dict(row)
        result["api_key"] = api_key
        return result


async def list_integrations() -> List[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch(f"SELECT {_PUBLIC_COLUMNS} FROM integrations ORDER BY created_at DESC")
        return [_row_to_dict(row) for row in rows]


async def revoke_integration(integration_id: str) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            "UPDATE integrations SET revoked_at = now() WHERE id = $1 AND revoked_at IS NULL RETURNING id",
            uuid.UUID(integration_id),
        )
        return row is not None


async def resolve_key(key: str) -> Optional[str]:
    """Returns the integration's name if `key` matches an active (non-revoked)
    integration, else None. Bumps last_used_at on a match - fire-and-forget
    within the same round trip, not worth a separate call since this already
    runs on the hot path of every authenticated request using this key."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            """
            UPDATE integrations SET last_used_at = now()
            WHERE key_hash = $1 AND revoked_at IS NULL
            RETURNING name
            """,
            _hash_key(key),
        )
        return row["name"] if row else None
