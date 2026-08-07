import json
import logging
import uuid
from typing import Any, Dict, List, Optional

import asyncpg

from api.config import SCAN_HISTORY_RETENTION_DAYS
from api.db import get_pool

logger = logging.getLogger("argus.jobs")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    id UUID PRIMARY KEY,
    scan_type TEXT NOT NULL,
    policy TEXT NOT NULL,
    source JSONB NOT NULL DEFAULT '{}'::jsonb,
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""
_CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_jobs_submitted_at ON jobs (submitted_at DESC)"

# Same reasoning as history._schema_ready: schema is per-database, so this only
# needs to run once per process even though many pooled connections pass through
# _ensure_schema below.
_schema_ready = False


async def _ensure_schema(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    global _schema_ready
    if _schema_ready:
        return
    await conn.execute(_CREATE_TABLE_SQL)
    await conn.execute(_CREATE_INDEX_SQL)
    _schema_ready = True


async def _delete_expired(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    """Same piggyback-on-writes retention as scan_history, reusing its retention
    window rather than introducing a second knob for what's still an audit-adjacent
    table - a submitted-job record is no more sensitive to keep around than a
    completed scan's metadata."""
    await conn.execute(
        "DELETE FROM jobs WHERE submitted_at < now() - make_interval(days => $1)",
        SCAN_HISTORY_RETENTION_DAYS,
    )


async def record_job(job_id: str, scan_type: str, policy: str, source: Dict[str, Any]) -> None:
    """Fire-and-forget, same reasoning as history.record_scan: a submission isn't
    the caller's request - the Celery task is already enqueued by the time this
    runs - so a tracking-write failure must not surface as a job-submission failure."""
    try:
        pool = await get_pool()
    except Exception:
        logger.exception("Could not connect to Postgres to record job submission")
        return

    try:
        async with pool.acquire() as conn:
            await _ensure_schema(conn)

            try:
                await _delete_expired(conn)
            except Exception:
                logger.exception("Could not delete expired job records")

            await conn.execute(
                """
                INSERT INTO jobs (id, scan_type, policy, source)
                VALUES ($1, $2, $3, $4::jsonb)
                ON CONFLICT (id) DO NOTHING
                """,
                uuid.UUID(job_id),
                scan_type,
                policy,
                json.dumps(source),
            )
    except Exception:
        logger.exception("Could not write job submission record")


def _row_to_dict(row: asyncpg.Record) -> Dict[str, Any]:
    data = dict(row)
    data["id"] = str(data["id"])
    data["submitted_at"] = data["submitted_at"].isoformat()
    if isinstance(data.get("source"), str):
        data["source"] = json.loads(data["source"])
    return data


async def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Looks up a single submission record - used by POST /jobs/{id}/retry to
    recover the original scan_type/policy/source needed to re-enqueue a failed
    job, since (like list_jobs) this table has no status of its own."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            "SELECT id, scan_type, policy, source, submitted_at FROM jobs WHERE id = $1", uuid.UUID(job_id)
        )
        return _row_to_dict(row) if row else None


async def list_jobs(limit: int = 50) -> List[Dict[str, Any]]:
    """Returns submitted jobs newest first. This table only records *that* a job
    was submitted (id/type/policy/source) - live status is deliberately not stored
    here and must be read from Celery's own result backend (see GET /jobs and
    GET /jobs/{id} in api/main.py), so there's exactly one source of truth for
    whether a job is pending/started/succeeded/failed."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch(
            "SELECT id, scan_type, policy, source, submitted_at FROM jobs ORDER BY submitted_at DESC LIMIT $1",
            limit,
        )
        return [_row_to_dict(row) for row in rows]
