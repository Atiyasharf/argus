import json
import logging
import uuid
from typing import Any, Dict, List, Optional, Sequence

import asyncpg

from api.config import DATABASE_URL, SCAN_HISTORY_RETENTION_DAYS

logger = logging.getLogger("argus.history")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS scan_history (
    id UUID PRIMARY KEY,
    scan_type TEXT NOT NULL,
    mode TEXT NOT NULL,
    policy TEXT NOT NULL,
    classification TEXT NOT NULL,
    match_count INTEGER NOT NULL,
    source JSONB NOT NULL DEFAULT '{}'::jsonb,
    matches JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""
_CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_scan_history_created_at ON scan_history (created_at DESC)"


async def _connect() -> asyncpg.Connection:
    """Opens a fresh connection per call rather than pooling - simplest thing that
    works for this pass' scan volume. Revisit with a pool if write volume grows."""
    conn = await asyncpg.connect(DATABASE_URL)
    await conn.execute(_CREATE_TABLE_SQL)
    await conn.execute(_CREATE_INDEX_SQL)
    return conn


def _strip_matched_text(match: Dict[str, Any]) -> Dict[str, Any]:
    """The one place that guarantees actual matched values never reach this table -
    only structural metadata (type, tier, confidence, span, source location)."""
    return {key: value for key, value in match.items() if key != "text"}


async def _delete_expired(conn: asyncpg.Connection) -> None:
    """Retention enforcement, piggybacked on every write rather than a separate
    scheduled job - no new infrastructure needed, and the created_at index makes
    this cheap even when it deletes nothing. Runs opportunistically: cleanup only
    happens when scans are actively occurring, which is fine for an audit table."""
    await conn.execute(
        "DELETE FROM scan_history WHERE created_at < now() - make_interval(days => $1)",
        SCAN_HISTORY_RETENTION_DAYS,
    )


async def record_scan(
    scan_id: str,
    scan_type: str,
    mode: str,
    policy: str,
    classification: str,
    matches: Sequence[Dict[str, Any]],
    source: Dict[str, Any],
) -> None:
    """Fire-and-forget audit write. Never raises - a history-recording failure
    must not take down the actual scan response the caller is waiting on."""
    stripped = [_strip_matched_text(m) for m in matches]
    try:
        conn = await _connect()
    except Exception:
        logger.exception("Could not connect to Postgres to record scan history")
        return

    try:
        await _delete_expired(conn)
    except Exception:
        # Not fatal - a failed cleanup pass shouldn't block recording this scan.
        logger.exception("Could not delete expired scan history rows")

    try:
        await conn.execute(
            """
            INSERT INTO scan_history (id, scan_type, mode, policy, classification, match_count, source, matches)
            VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8::jsonb)
            ON CONFLICT (id) DO NOTHING
            """,
            uuid.UUID(scan_id),
            scan_type,
            mode,
            policy,
            classification,
            len(stripped),
            json.dumps(source),
            json.dumps(stripped),
        )
    except Exception:
        logger.exception("Could not write scan history")
    finally:
        await conn.close()


def _row_to_dict(row: asyncpg.Record) -> Dict[str, Any]:
    data = dict(row)
    data["id"] = str(data["id"])
    data["created_at"] = data["created_at"].isoformat()
    if isinstance(data.get("source"), str):
        data["source"] = json.loads(data["source"])
    if "matches" in data and isinstance(data["matches"], str):
        data["matches"] = json.loads(data["matches"])
    return data


async def list_scans(limit: int = 50, scan_type: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = await _connect()
    try:
        columns = "id, scan_type, mode, policy, classification, match_count, source, created_at"
        if scan_type:
            rows = await conn.fetch(
                f"SELECT {columns} FROM scan_history WHERE scan_type = $1 ORDER BY created_at DESC LIMIT $2",
                scan_type,
                limit,
            )
        else:
            rows = await conn.fetch(f"SELECT {columns} FROM scan_history ORDER BY created_at DESC LIMIT $1", limit)
        return [_row_to_dict(row) for row in rows]
    finally:
        await conn.close()


async def get_scan(scan_id: str) -> Optional[Dict[str, Any]]:
    conn = await _connect()
    try:
        row = await conn.fetchrow("SELECT * FROM scan_history WHERE id = $1", uuid.UUID(scan_id))
        return _row_to_dict(row) if row else None
    finally:
        await conn.close()


async def delete_scan(scan_id: str) -> bool:
    """Manual deletion on demand, unlike record_scan this is NOT fire-and-forget -
    a caller who explicitly asked to delete a record needs to know whether it
    actually happened, so failures propagate normally rather than being logged
    and swallowed. Returns whether a row was actually deleted."""
    conn = await _connect()
    try:
        row = await conn.fetchrow("DELETE FROM scan_history WHERE id = $1 RETURNING id", uuid.UUID(scan_id))
        return row is not None
    finally:
        await conn.close()
