import json
import logging
import uuid
from typing import Any, Dict, List, Optional

import asyncpg

from api import crypto
from api.db import get_pool
from engine.policy import load_policy_pack

logger = logging.getLogger("argus.schedules")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS scheduled_scans (
    id UUID PRIMARY KEY,
    scan_type TEXT NOT NULL,
    policy TEXT NOT NULL,
    interval_minutes INTEGER NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    dsn_encrypted BYTEA,
    file_content BYTEA,
    file_content_type TEXT,
    filename TEXT,
    last_run_at TIMESTAMPTZ,
    last_run_status TEXT,
    last_run_error TEXT,
    last_job_id UUID,
    next_run_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""
_CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_scheduled_scans_due ON scheduled_scans (enabled, next_run_at)"

# Same per-database-not-per-connection reasoning as history._schema_ready / jobs._schema_ready.
_schema_ready = False

_SCAN_TYPES = {"db", "db_discover", "s3", "s3_prefix", "file", "folder"}

# The Celery Beat poll runs every 60s (see api/tasks.py) - anything shorter than
# this floor couldn't actually run more often than that anyway, so a smaller
# value would just be misleading. Mainly guards against a typo (e.g. seconds
# entered where minutes were meant) hammering a source unintentionally.
_MIN_INTERVAL_MINUTES = 5

# Columns safe to hand back from the API - excludes dsn_encrypted/file_content
# (the actual secret/blob). filename isn't secret and the dashboard needs it
# to show which file a 'file'-type schedule rescans each interval, so it's
# included even though it lives alongside the blob columns; file_content
# itself is never selected here, only read by the firing logic below.
_PUBLIC_COLUMNS = (
    "id, scan_type, policy, interval_minutes, enabled, config, filename, "
    "last_run_at, last_run_status, last_run_error, last_job_id, next_run_at, created_at"
)


class InvalidSchedule(ValueError):
    """Raised for any user-input problem (bad scan_type, bad policy, missing
    source fields, missing/invalid encryption key for a db schedule) - the
    message is shown directly in the dashboard's create-schedule form."""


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
    if isinstance(data.get("config"), str):
        data["config"] = json.loads(data["config"])
    for ts_field in ("last_run_at", "next_run_at", "created_at"):
        if data.get(ts_field) is not None:
            data[ts_field] = data[ts_field].isoformat()
    if data.get("last_job_id") is not None:
        data["last_job_id"] = str(data["last_job_id"])
    return data


def _validate_source(
    scan_type: str,
    config: Dict[str, Any],
    dsn: Optional[str],
    file_content: Optional[bytes],
    filename: Optional[str],
) -> Optional[bytes]:
    """Returns the encrypted DSN to store (db only), raising InvalidSchedule
    for anything missing. Encryption happens here rather than in the caller
    so create_schedule has one place that either fully succeeds or raises."""
    if scan_type == "db":
        if not dsn or not dsn.strip():
            raise InvalidSchedule("A database schedule needs a connection string")
        if not config.get("table"):
            raise InvalidSchedule("A database schedule needs a table name")
        try:
            return crypto.encrypt_dsn(dsn)
        except crypto.EncryptionKeyUnavailable as exc:
            raise InvalidSchedule(str(exc)) from exc
    elif scan_type == "db_discover":
        # No table requirement, unlike "db" above - every table name comes
        # from the database's own catalog at firing time, the same reasoning
        # POST /scan/db/discover/async already uses.
        if not dsn or not dsn.strip():
            raise InvalidSchedule("A database discovery schedule needs a connection string")
        try:
            return crypto.encrypt_dsn(dsn)
        except crypto.EncryptionKeyUnavailable as exc:
            raise InvalidSchedule(str(exc)) from exc
    elif scan_type == "s3":
        if not config.get("bucket") or not config.get("key"):
            raise InvalidSchedule("An S3 schedule needs a bucket and a key")
    elif scan_type == "s3_prefix":
        if not config.get("bucket"):
            raise InvalidSchedule("An S3 prefix schedule needs a bucket")
    elif scan_type == "file":
        if not file_content or not filename:
            raise InvalidSchedule("A file schedule needs an uploaded file")
    elif scan_type == "folder":
        # Nothing to require here - `path` (even "", meaning the whole
        # configured root) has no mandatory field the way s3_prefix's bucket
        # does, and there's no secret to encrypt (a relative path isn't a
        # credential). Whether the server even allows this at all is gated
        # by LOCAL_SCAN_ROOT at firing/request time, not here - the same
        # split db_discover uses for its own scan_database dependency.
        pass
    return None


async def create_schedule(
    scan_type: str,
    policy: str,
    interval_minutes: int,
    config: Dict[str, Any],
    dsn: Optional[str] = None,
    file_content: Optional[bytes] = None,
    filename: Optional[str] = None,
    file_content_type: Optional[str] = None,
) -> Dict[str, Any]:
    if scan_type not in _SCAN_TYPES:
        raise InvalidSchedule(f"Unknown scan_type '{scan_type}' - must be one of {sorted(_SCAN_TYPES)}")
    if interval_minutes < _MIN_INTERVAL_MINUTES:
        raise InvalidSchedule(f"interval_minutes must be at least {_MIN_INTERVAL_MINUTES}")
    try:
        load_policy_pack(policy)
    except ValueError as exc:
        raise InvalidSchedule(str(exc)) from exc

    dsn_encrypted = _validate_source(scan_type, config, dsn, file_content, filename)

    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            f"""
            INSERT INTO scheduled_scans
                (id, scan_type, policy, interval_minutes, config, dsn_encrypted,
                 file_content, file_content_type, filename, next_run_at)
            VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7, $8, $9, now() + make_interval(mins => $4))
            RETURNING {_PUBLIC_COLUMNS}
            """,
            uuid.uuid4(),
            scan_type,
            policy,
            interval_minutes,
            json.dumps(config),
            dsn_encrypted,
            file_content,
            file_content_type,
            filename,
        )
        return _row_to_dict(row)


async def list_schedules() -> List[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch(f"SELECT {_PUBLIC_COLUMNS} FROM scheduled_scans ORDER BY created_at DESC")
        return [_row_to_dict(row) for row in rows]


async def get_schedule(schedule_id: str) -> Optional[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            f"SELECT {_PUBLIC_COLUMNS} FROM scheduled_scans WHERE id = $1", uuid.UUID(schedule_id)
        )
        return _row_to_dict(row) if row else None


async def update_schedule(
    schedule_id: str, enabled: Optional[bool] = None, interval_minutes: Optional[int] = None
) -> Optional[Dict[str, Any]]:
    if interval_minutes is not None and interval_minutes < _MIN_INTERVAL_MINUTES:
        raise InvalidSchedule(f"interval_minutes must be at least {_MIN_INTERVAL_MINUTES}")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        # Re-enabling (false -> true) recomputes next_run_at from now, so a
        # schedule paused for a week doesn't immediately fire a backlog the
        # instant it's resumed - see api/tasks.py's next_run_at comment for
        # the same self-healing reasoning applied to normal firing.
        row = await conn.fetchrow(
            f"""
            UPDATE scheduled_scans
            SET
                interval_minutes = COALESCE($3, interval_minutes),
                enabled = COALESCE($2, enabled),
                next_run_at = CASE
                    WHEN $2 IS TRUE AND enabled IS FALSE
                        THEN now() + make_interval(mins => COALESCE($3, interval_minutes))
                    ELSE next_run_at
                END
            WHERE id = $1
            RETURNING {_PUBLIC_COLUMNS}
            """,
            uuid.UUID(schedule_id),
            enabled,
            interval_minutes,
        )
        return _row_to_dict(row) if row else None


async def delete_schedule(schedule_id: str) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow("DELETE FROM scheduled_scans WHERE id = $1 RETURNING id", uuid.UUID(schedule_id))
        return row is not None


async def due_schedule_ids() -> List[str]:
    """Cheap lookup of what's due - api/tasks.py's poller claims each one
    individually right after via claim_schedule() rather than acting on this
    list directly, so a row that's already been claimed by an overlapping
    poll cycle is simply skipped instead of double-fired."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch("SELECT id FROM scheduled_scans WHERE enabled AND next_run_at <= now()")
        return [str(row["id"]) for row in rows]


async def claim_schedule(schedule_id: str) -> Optional[Dict[str, Any]]:
    """Atomically claims a due schedule for firing: advances next_run_at (and
    last_run_at) in the same statement that checks it's still due, so two
    overlapping poll cycles can't both fire it. Returns every column
    including dsn_encrypted/file_content - only api/tasks.py's firing logic
    should ever call this; never route its result back through the API."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow(
            """
            UPDATE scheduled_scans
            SET next_run_at = now() + make_interval(mins => interval_minutes),
                last_run_at = now()
            WHERE id = $1 AND enabled AND next_run_at <= now()
            RETURNING *
            """,
            uuid.UUID(schedule_id),
        )
        return _row_to_dict(row) if row else None


async def mark_run_result(schedule_id: str, status: str, error: Optional[str], job_id: Optional[str]) -> None:
    """Records whether the *enqueue* succeeded, not whether the scan itself
    succeeded - that lives on the normal jobs/scan_history rows, reachable via
    last_job_id. Swallows its own failures like history.record_scan/
    jobs.record_job: this runs inside the poll loop, not a request a caller
    is waiting on, so a tracking-write failure here must not crash the loop."""
    try:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await _ensure_schema(conn)
            await conn.execute(
                "UPDATE scheduled_scans SET last_run_status = $2, last_run_error = $3, last_job_id = $4 "
                "WHERE id = $1",
                uuid.UUID(schedule_id),
                status,
                error,
                uuid.UUID(job_id) if job_id else None,
            )
    except Exception:
        logger.exception("Could not record run result for schedule %s", schedule_id)
