import json
import uuid
from typing import Any, Dict, List, Optional

import asyncpg

from api.db import get_pool
from engine.policy import Tier, load_policy_pack

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS custom_policies (
    id UUID PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    tiers JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""

# Same per-database-not-per-connection reasoning as history._schema_ready / schedules._schema_ready.
_schema_ready = False

_PUBLIC_COLUMNS = "id, name, tiers, created_at"

# default.yaml is already this codebase's de facto canonical list of every
# detector type - every detector has an entry there with a comment
# explaining its tier (see policies/README.md) - reusing it here rather than
# hand-maintaining a second list that would drift as detectors are added.
_RESERVED_NAMES = {"default", "banking", "telecom", "government", "healthcare", "eu-gdpr", "uae-pdpl"}


class InvalidCustomPolicy(ValueError):
    """Raised for any user-input problem - name collides with a built-in pack,
    empty name, unknown detector type, or invalid tier value. The message is
    shown directly in the dashboard's create/edit-policy form."""


async def _ensure_schema(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    global _schema_ready
    if _schema_ready:
        return
    await conn.execute(_CREATE_TABLE_SQL)
    _schema_ready = True


def _row_to_dict(row: asyncpg.Record) -> Dict[str, Any]:
    data = dict(row)
    data["id"] = str(data["id"])
    if isinstance(data.get("tiers"), str):
        data["tiers"] = json.loads(data["tiers"])
    data["created_at"] = data["created_at"].isoformat()
    return data


def known_detector_types() -> List[str]:
    return list(load_policy_pack("default").keys())


def _validate(name: str, tiers: Dict[str, str]) -> None:
    if not name or not name.strip():
        raise InvalidCustomPolicy("A custom policy needs a name")
    if name.strip() in _RESERVED_NAMES:
        raise InvalidCustomPolicy(f"{name.strip()!r} is a built-in policy pack name - choose a different name")

    valid_detectors = set(known_detector_types())
    valid_tiers = {t.value for t in Tier}
    for detector, tier in tiers.items():
        if detector not in valid_detectors:
            raise InvalidCustomPolicy(f"Unknown detector type: {detector!r}")
        if tier not in valid_tiers:
            raise InvalidCustomPolicy(f"Invalid tier {tier!r} for detector {detector!r} - must be one of {sorted(valid_tiers)}")


async def create_policy(name: str, tiers: Dict[str, str]) -> Dict[str, Any]:
    _validate(name, tiers)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        try:
            row = await conn.fetchrow(
                f"""
                INSERT INTO custom_policies (id, name, tiers)
                VALUES ($1, $2, $3::jsonb)
                RETURNING {_PUBLIC_COLUMNS}
                """,
                uuid.uuid4(),
                name.strip(),
                json.dumps(tiers),
            )
        except asyncpg.UniqueViolationError:
            raise InvalidCustomPolicy(f"A custom policy named {name.strip()!r} already exists")
        return _row_to_dict(row)


async def list_policies() -> List[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch(f"SELECT {_PUBLIC_COLUMNS} FROM custom_policies ORDER BY created_at DESC")
        return [_row_to_dict(row) for row in rows]


async def update_policy(
    policy_id: str, name: Optional[str] = None, tiers: Optional[Dict[str, str]] = None
) -> Optional[Dict[str, Any]]:
    if name is not None or tiers is not None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await _ensure_schema(conn)
            existing = await conn.fetchrow(f"SELECT {_PUBLIC_COLUMNS} FROM custom_policies WHERE id = $1", uuid.UUID(policy_id))
            if existing is None:
                return None
            current = _row_to_dict(existing)
            _validate(name if name is not None else current["name"], tiers if tiers is not None else current["tiers"])
            try:
                row = await conn.fetchrow(
                    f"""
                    UPDATE custom_policies
                    SET name = COALESCE($2, name), tiers = COALESCE($3::jsonb, tiers)
                    WHERE id = $1
                    RETURNING {_PUBLIC_COLUMNS}
                    """,
                    uuid.UUID(policy_id),
                    name.strip() if name is not None else None,
                    json.dumps(tiers) if tiers is not None else None,
                )
            except asyncpg.UniqueViolationError:
                raise InvalidCustomPolicy(f"A custom policy named {(name or '').strip()!r} already exists")
            return _row_to_dict(row) if row else None
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(f"SELECT {_PUBLIC_COLUMNS} FROM custom_policies WHERE id = $1", uuid.UUID(policy_id))
        return _row_to_dict(row) if row else None


async def delete_policy(policy_id: str) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow("DELETE FROM custom_policies WHERE id = $1 RETURNING id", uuid.UUID(policy_id))
        return row is not None


async def get_policy_tiers(name: str) -> Optional[Dict[str, Tier]]:
    """DB lookup by name - the one function the scan path actually calls.
    Returns None if no custom policy has this name (the caller then knows to
    treat `name` as an unknown policy entirely, having already ruled out the
    built-in YAML packs first)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow("SELECT tiers FROM custom_policies WHERE name = $1", name)
        if row is None:
            return None
        raw = row["tiers"]
        if isinstance(raw, str):
            raw = json.loads(raw)
        return {detector: Tier(tier) for detector, tier in raw.items()}
