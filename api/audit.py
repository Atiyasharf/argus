import json
import logging
import uuid
from typing import Any, Dict, List, Optional

import asyncpg

from api.db import get_pool

logger = logging.getLogger("argus.audit")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS audit_log (
    id UUID PRIMARY KEY,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT,
    actor TEXT,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""
_CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_audit_log_created_at ON audit_log (created_at DESC)"

# Same per-database-not-per-connection reasoning as history.py/false_positives.py's _schema_ready.
_schema_ready = False

_COLUMNS = "id, action, resource_type, resource_id, actor, details, created_at"


async def _ensure_schema(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    global _schema_ready
    if _schema_ready:
        return
    await conn.execute(_CREATE_TABLE_SQL)
    await conn.execute(_CREATE_INDEX_SQL)
    _schema_ready = True


def _row_to_dict(row: asyncpg.Record) -> Dict[str, Any]:
    data = dict(row)
    data["id"] = str(data["id"])
    if isinstance(data.get("details"), str):
        data["details"] = json.loads(data["details"])
    data["created_at"] = data["created_at"].isoformat()
    return data


async def record_action(
    action: str,
    resource_type: str,
    actor: Optional[str],
    resource_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    """Fire-and-forget, same reasoning as history.record_scan: recording that
    an admin action happened must never be what makes that action fail - a
    Postgres hiccup here shouldn't turn a successful pattern creation into a
    500. `details` is deliberately small context only (a name, a scope, a
    count) - never a pattern's regex or a policy's full tier map, so the
    audit trail itself never becomes a second copy of sensitive config."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await _ensure_schema(conn)
            await conn.execute(
                """
                INSERT INTO audit_log (id, action, resource_type, resource_id, actor, details)
                VALUES ($1, $2, $3, $4, $5, $6::jsonb)
                """,
                uuid.uuid4(),
                action,
                resource_type,
                resource_id,
                actor,
                json.dumps(details or {}),
            )
    except Exception:
        logger.exception("Could not write audit log entry for action %r", action)


async def list_actions(limit: int = 50) -> List[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch(f"SELECT {_COLUMNS} FROM audit_log ORDER BY created_at DESC LIMIT $1", limit)
        return [_row_to_dict(row) for row in rows]
