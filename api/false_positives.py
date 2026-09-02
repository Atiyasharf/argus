import logging
import uuid
from typing import Any, Dict, List, Optional

import asyncpg

from api.db import get_pool

logger = logging.getLogger("argus.false_positives")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS false_positives (
    id UUID PRIMARY KEY,
    scan_id UUID NOT NULL,
    match_index INTEGER NOT NULL,
    detector_type TEXT NOT NULL,
    confidence TEXT NOT NULL,
    flagged_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (scan_id, match_index)
)
"""
_CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_false_positives_created_at ON false_positives (created_at DESC)"

# Same per-process gate as history.py's _schema_ready - schema is per-database,
# not per-connection, so this only needs to run once even though many pooled
# connections flow through _ensure_schema below.
_schema_ready = False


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
    data["scan_id"] = str(data["scan_id"])
    data["created_at"] = data["created_at"].isoformat()
    return data


_COLUMNS = "id, scan_id, match_index, detector_type, confidence, flagged_by, created_at"


async def create_false_positive(
    scan_id: str,
    match_index: int,
    detector_type: str,
    confidence: str,
    flagged_by: Optional[str] = None,
) -> Dict[str, Any]:
    """Records that a specific match (identified by its position within a
    scan's matches array - there's no other stable per-match identity, see
    api/main.py's _match_dicts) was reviewed and judged not sensitive.
    Deliberately never stores the matched value itself - same rule as
    scan_history (history.py's _strip_matched_text); the caller only ever
    supplies scan_id + match_index, and detector_type/confidence are read
    from the already-stripped scan_history row server-side, so there's no
    path for raw text to reach this table at all.

    Re-flagging the same match is idempotent (UNIQUE(scan_id, match_index)) -
    returns the original record rather than erroring or duplicating it."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        new_id = uuid.uuid4()
        row = await conn.fetchrow(
            f"""
            INSERT INTO false_positives (id, scan_id, match_index, detector_type, confidence, flagged_by)
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT (scan_id, match_index) DO NOTHING
            RETURNING {_COLUMNS}
            """,
            new_id,
            uuid.UUID(scan_id),
            match_index,
            detector_type,
            confidence,
            flagged_by,
        )
        if row is None:
            row = await conn.fetchrow(
                f"SELECT {_COLUMNS} FROM false_positives WHERE scan_id = $1 AND match_index = $2",
                uuid.UUID(scan_id),
                match_index,
            )
        return _row_to_dict(row)


async def list_false_positives(limit: int = 50) -> List[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch(
            f"SELECT {_COLUMNS} FROM false_positives ORDER BY created_at DESC LIMIT $1", limit
        )
        return [_row_to_dict(row) for row in rows]
