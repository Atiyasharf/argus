import asyncio
import base64
from typing import Any, Dict, List, Optional, Sequence, Tuple

from celery import Celery

from api import crypto, custom_patterns, custom_policies, history, jobs, schedules
from api.config import LOCAL_SCAN_ROOT, REDIS_URL, S3_ENDPOINT_URL, S3_REGION_NAME
from engine.connectors import archive as archive_connector
from engine.connectors import db as db_connector
from engine.connectors import db_dispatch
from engine.connectors import file as file_connector
from engine.connectors import folder as folder_connector
from engine.connectors import s3 as s3_connector
from engine.detectors import detect_all
from engine.detectors.base import Match
from engine.policy import Tier, classify_matches, load_policy_pack, overall_tier

celery_app = Celery("argus", broker=REDIS_URL, backend=REDIS_URL)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    result_expires=60 * 60 * 24,  # Redis is the result store for this pass, not a durable audit log
)
# The only entry Beat itself needs to know about - it just enqueues this one
# task on a timer, it never touches Postgres or decrypts anything (see
# poll_scheduled_scans_task below, which does the real work in a `worker`
# process). Keep this interval and the "singleton beat process" assumption in
# mind together: if `beat` were ever scaled beyond one replica, each replica
# would independently enqueue this every 60s, multiplying firings.
celery_app.conf.beat_schedule = {
    "poll-scheduled-scans": {"task": "argus.poll_scheduled_scans", "schedule": 60.0},
}

_worker_loop: Optional[asyncio.AbstractEventLoop] = None


def _run_coro(coro: Any) -> Any:
    """Runs a coroutine on one event loop reused for this worker process's entire
    lifetime, instead of asyncio.run()'s create-a-loop-then-close-it-per-call
    pattern - that pattern tore down the loop (and any connection pool bound to
    it, see api/db.py) after every single task, making pooling pointless for
    exactly the highest-volume write path in the system. Safe under Celery's
    default prefork pool: each worker process runs one task at a time, so nothing
    else can be driving this loop concurrently. A non-default `--pool=threads` or
    `--pool=gevent` worker would violate that assumption and would need a
    different bridge (e.g. one loop per thread) - noted here since nothing else
    in this codebase currently exercises those pool types."""
    global _worker_loop
    if _worker_loop is None or _worker_loop.is_closed():
        _worker_loop = asyncio.new_event_loop()
    return _worker_loop.run_until_complete(coro)


def _classify(
    matches: Sequence[Match], policy: str = "default", custom_tiers: Optional[Dict[str, Tier]] = None
) -> Tuple[List[Tier], Tier]:
    tiers = classify_matches(matches, policy=policy, custom_tiers=custom_tiers)
    return tiers, overall_tier(tiers)


def _load_custom_patterns():
    """Sync wrapper for the async DB read - loaded fresh per task run (not
    cached), same reasoning as the sync endpoints in api/main.py: a pattern
    toggled off or deleted takes effect on the very next scan."""
    return _run_coro(custom_patterns.load_active_patterns())


async def _resolve_policy_async(policy: str) -> Tuple[str, Dict[str, Tier]]:
    """Same resolution api/main.py's _resolve_policy does - the task only
    ever receives the plain `policy: str` name (task args must be JSON-safe;
    no change to that shape), so the worker re-derives the actual tiers
    itself rather than the endpoint passing a resolved dict through Celery.
    A ValueError here can't actually happen in practice - the endpoint that
    enqueued this already called _resolve_policy and would have 400'd before
    .delay() if `policy` were neither a real pack nor a custom one - but it's
    left uncaught rather than swallowed, since a task that hit this would
    indicate the custom policy was deleted in the gap between enqueueing and
    running, which should surface as a failed job, not a scan silently
    misclassified as some fallback pack."""
    try:
        load_policy_pack(policy)
        return policy, {}
    except ValueError:
        custom_tiers = await custom_policies.get_policy_tiers(policy)
        if custom_tiers is None:
            raise
        return "default", custom_tiers


def _resolve_policy_sync(policy: str) -> Tuple[str, Dict[str, Tier]]:
    """Sync wrapper for the tasks that call classify_matches directly on the
    worker's own thread (not already inside an async _run(), unlike
    scan_db_task below) - same _run_coro bridge as _load_custom_patterns."""
    return _run_coro(_resolve_policy_async(policy))


def _match_dicts(matches: Sequence[Match], tiers: Sequence[Tier]) -> List[Dict[str, Any]]:
    return [
        {
            "type": match.detector,
            "text": match.text,
            "start": match.start,
            "end": match.end,
            "confidence": match.confidence.value,
            "sensitivity": tier.value,
        }
        for match, tier in zip(matches, tiers)
    ]


@celery_app.task(name="argus.scan_file", bind=True)
def scan_file_task(self, filename: str, content_b64: str, policy: str = "default") -> Dict[str, Any]:
    scan_id = self.request.id
    content = base64.b64decode(content_b64)
    try:
        text = file_connector.extract_text(filename, content)
    except ValueError as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    base_policy, policy_tiers = _resolve_policy_sync(policy)
    custom_defs, pattern_tiers = _load_custom_patterns()
    matches = detect_all(text, custom_patterns=custom_defs)
    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
    match_dicts = _match_dicts(matches, tiers)
    _run_coro(
        history.record_scan(
            scan_id, "file", "async", policy, overall.value, match_dicts, source={"filename": filename}
        )
    )
    return {
        "scan_id": scan_id,
        "filename": filename,
        "policy": policy,
        "classification": overall.value,
        "matches": match_dicts,
    }


@celery_app.task(name="argus.scan_db", bind=True)
def scan_db_task(
    self, dsn: str, table: str, columns: Optional[List[str]], limit: int, policy: str = "default"
) -> Dict[str, Any]:
    scan_id = self.request.id
    try:
        db_connector.validate_identifier(table)
        for column in columns or []:
            db_connector.validate_identifier(column)
    except ValueError as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    async def _run() -> Dict[str, Any]:
        base_policy, policy_tiers = await _resolve_policy_async(policy)
        custom_defs, pattern_tiers = await custom_patterns.load_active_patterns()

        try:
            matches, rows_scanned, result_columns = await db_dispatch.scan_database(
                dsn, table, columns, limit, custom_defs
            )
        except db_dispatch.UnsupportedDatabaseScheme as exc:
            return {"scan_id": scan_id, "error": str(exc)}
        except db_dispatch.DatabaseConnectionError:
            # Same reasoning as the sync endpoint: don't forward driver internals,
            # the DSN carries credentials.
            return {"scan_id": scan_id, "error": "Could not connect to the database with the given DSN."}
        except Exception as exc:
            return {"scan_id": scan_id, "error": f"Scan failed: {exc}"}

        tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
        match_dicts = _match_dicts(matches, tiers)
        await history.record_scan(
            scan_id,
            "db",
            "async",
            policy,
            overall.value,
            match_dicts,
            source={"table": table, "columns": result_columns, "rows_scanned": rows_scanned},
        )
        return {
            "scan_id": scan_id,
            "table": table,
            "columns": result_columns,
            "rows_scanned": rows_scanned,
            "policy": policy,
            "classification": overall.value,
            "matches": match_dicts,
        }

    return _run_coro(_run())


@celery_app.task(name="argus.scan_db_discover", bind=True)
def scan_db_discover_task(self, dsn: str, max_tables: int, limit: int, policy: str = "default") -> Dict[str, Any]:
    """Whole-database analogue of scan_s3_prefix_task above - discover every
    table (via db_dispatch.discover_and_scan_database) rather than scanning
    one caller-named table. No identifier validation needed up front here
    (unlike scan_db_task) - every table name comes from the database's own
    catalog, not from caller input."""
    scan_id = self.request.id

    async def _run() -> Dict[str, Any]:
        base_policy, policy_tiers = await _resolve_policy_async(policy)
        custom_defs, pattern_tiers = await custom_patterns.load_active_patterns()

        try:
            result = await db_dispatch.discover_and_scan_database(dsn, max_tables, limit, custom_defs)
        except db_dispatch.UnsupportedDatabaseScheme as exc:
            return {"scan_id": scan_id, "error": str(exc)}
        except db_dispatch.DatabaseConnectionError:
            # Same reasoning as scan_db_task: don't forward driver internals,
            # the DSN carries credentials.
            return {"scan_id": scan_id, "error": "Could not connect to the database with the given DSN."}
        except Exception as exc:
            return {"scan_id": scan_id, "error": f"Scan failed: {exc}"}

        matches = result["matches"]
        tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
        match_dicts = [
            {
                "type": match.detector,
                "text": match.text,
                "start": match.start,
                "end": match.end,
                "confidence": match.confidence.value,
                "sensitivity": tier.value,
                "table": match.metadata["table"],
                "column": match.metadata["column"],
                "row": match.metadata["row"],
            }
            for match, tier in zip(matches, tiers)
        ]
        await history.record_scan(
            scan_id,
            "db_discover",
            "async",
            policy,
            overall.value,
            match_dicts,
            source={
                "max_tables": max_tables,
                "scanned_tables": result["scanned_tables"],
                "skipped": result["skipped"],
                "truncated": result["truncated"],
            },
        )
        return {
            "scan_id": scan_id,
            "policy": policy,
            "classification": overall.value,
            "scanned_tables": result["scanned_tables"],
            "skipped": result["skipped"],
            "truncated": result["truncated"],
            "matches": match_dicts,
        }

    return _run_coro(_run())


@celery_app.task(name="argus.scan_s3", bind=True)
def scan_s3_task(self, bucket: str, key: str, policy: str = "default") -> Dict[str, Any]:
    scan_id = self.request.id
    try:
        text = s3_connector.fetch_object_text(bucket, key, endpoint_url=S3_ENDPOINT_URL, region_name=S3_REGION_NAME)
    except ValueError as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    base_policy, policy_tiers = _resolve_policy_sync(policy)
    custom_defs, pattern_tiers = _load_custom_patterns()
    matches = detect_all(text, custom_patterns=custom_defs)
    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
    match_dicts = _match_dicts(matches, tiers)
    _run_coro(
        history.record_scan(
            scan_id, "s3", "async", policy, overall.value, match_dicts, source={"bucket": bucket, "key": key}
        )
    )
    return {
        "scan_id": scan_id,
        "bucket": bucket,
        "key": key,
        "policy": policy,
        "classification": overall.value,
        "matches": match_dicts,
    }


@celery_app.task(name="argus.scan_s3_prefix", bind=True)
def scan_s3_prefix_task(
    self, bucket: str, prefix: str, max_objects: int, policy: str = "default"
) -> Dict[str, Any]:
    scan_id = self.request.id
    base_policy, policy_tiers = _resolve_policy_sync(policy)
    custom_defs, pattern_tiers = _load_custom_patterns()
    try:
        result = s3_connector.scan_prefix(
            bucket,
            prefix,
            max_objects=max_objects,
            endpoint_url=S3_ENDPOINT_URL,
            region_name=S3_REGION_NAME,
            custom_patterns=custom_defs,
        )
    except ValueError as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    matches = result["matches"]
    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
    match_dicts = [
        {
            "type": match.detector,
            "text": match.text,
            "start": match.start,
            "end": match.end,
            "confidence": match.confidence.value,
            "sensitivity": tier.value,
            "key": match.metadata["key"],
        }
        for match, tier in zip(matches, tiers)
    ]
    _run_coro(
        history.record_scan(
            scan_id,
            "s3_prefix",
            "async",
            policy,
            overall.value,
            match_dicts,
            source={
                "bucket": bucket,
                "prefix": prefix,
                "scanned_keys": result["scanned_keys"],
                "skipped": result["skipped"],
                "truncated": result["truncated"],
            },
        )
    )
    return {
        "scan_id": scan_id,
        "bucket": bucket,
        "prefix": prefix,
        "policy": policy,
        "classification": overall.value,
        "scanned_keys": result["scanned_keys"],
        "skipped": result["skipped"],
        "truncated": result["truncated"],
        "matches": match_dicts,
    }


@celery_app.task(name="argus.scan_folder", bind=True)
def scan_folder_task(self, path: str, max_files: int, policy: str = "default") -> Dict[str, Any]:
    scan_id = self.request.id
    if not LOCAL_SCAN_ROOT:
        return {"scan_id": scan_id, "error": "Local folder scanning is disabled - the server has no LOCAL_SCAN_ROOT configured."}

    base_policy, policy_tiers = _resolve_policy_sync(policy)
    custom_defs, pattern_tiers = _load_custom_patterns()
    try:
        result = folder_connector.scan_folder(LOCAL_SCAN_ROOT, path, max_files=max_files, custom_patterns=custom_defs)
    except (ValueError, folder_connector.PathEscapesRoot) as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    matches = result["matches"]
    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
    match_dicts = [
        {
            "type": match.detector,
            "text": match.text,
            "start": match.start,
            "end": match.end,
            "confidence": match.confidence.value,
            "sensitivity": tier.value,
            "path": match.metadata["path"],
        }
        for match, tier in zip(matches, tiers)
    ]
    _run_coro(
        history.record_scan(
            scan_id,
            "folder",
            "async",
            policy,
            overall.value,
            match_dicts,
            source={
                "path": path,
                "scanned_paths": result["scanned_paths"],
                "skipped": result["skipped"],
                "truncated": result["truncated"],
            },
        )
    )
    return {
        "scan_id": scan_id,
        "path": path,
        "policy": policy,
        "classification": overall.value,
        "scanned_paths": result["scanned_paths"],
        "skipped": result["skipped"],
        "truncated": result["truncated"],
        "matches": match_dicts,
    }


@celery_app.task(name="argus.scan_folder_upload", bind=True)
def scan_folder_upload_task(
    self, files_b64: List[List[str]], max_files: int, policy: str = "default"
) -> Dict[str, Any]:
    """Browser-upload counterpart to scan_folder_task above - no
    LOCAL_SCAN_ROOT dependency at all, since the files already arrived as
    bytes in the original request rather than being read off the server's
    own filesystem. `files_b64` is a list of [relative_path, content_b64]
    pairs (a plain list-of-lists, not a list of tuples, since that's what
    survives the Celery/Redis JSON round trip)."""
    scan_id = self.request.id
    files = [(rel_path, base64.b64decode(content_b64)) for rel_path, content_b64 in files_b64]

    base_policy, policy_tiers = _resolve_policy_sync(policy)
    custom_defs, pattern_tiers = _load_custom_patterns()
    result = folder_connector.scan_uploaded_files(files, max_files=max_files, custom_patterns=custom_defs)

    matches = result["matches"]
    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
    match_dicts = [
        {
            "type": match.detector,
            "text": match.text,
            "start": match.start,
            "end": match.end,
            "confidence": match.confidence.value,
            "sensitivity": tier.value,
            "path": match.metadata["path"],
        }
        for match, tier in zip(matches, tiers)
    ]
    _run_coro(
        history.record_scan(
            scan_id,
            "folder_upload",
            "async",
            policy,
            overall.value,
            match_dicts,
            source={
                "scanned_paths": result["scanned_paths"],
                "skipped": result["skipped"],
                "truncated": result["truncated"],
            },
        )
    )
    return {
        "scan_id": scan_id,
        "policy": policy,
        "classification": overall.value,
        "scanned_paths": result["scanned_paths"],
        "skipped": result["skipped"],
        "truncated": result["truncated"],
        "matches": match_dicts,
    }


@celery_app.task(name="argus.scan_archive", bind=True)
def scan_archive_task(self, filename: str, content_b64: str, max_files: int, policy: str = "default") -> Dict[str, Any]:
    """Scans every file inside an uploaded archive (.zip/.tar/.tar.gz/.tgz/
    .gz/.7z) - same shape as scan_folder_upload_task above, one archive
    instead of many loose files. `content_b64` is the whole archive's own
    bytes, base64-encoded for the Celery/Redis JSON round trip."""
    scan_id = self.request.id
    content = base64.b64decode(content_b64)

    base_policy, policy_tiers = _resolve_policy_sync(policy)
    custom_defs, pattern_tiers = _load_custom_patterns()
    try:
        result = archive_connector.scan_archive(filename, content, max_files=max_files, custom_patterns=custom_defs)
    except (ValueError, archive_connector.UnsupportedArchiveType) as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    matches = result["matches"]
    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
    match_dicts = [
        {
            "type": match.detector,
            "text": match.text,
            "start": match.start,
            "end": match.end,
            "confidence": match.confidence.value,
            "sensitivity": tier.value,
            "path": match.metadata["path"],
        }
        for match, tier in zip(matches, tiers)
    ]
    _run_coro(
        history.record_scan(
            scan_id,
            "archive",
            "async",
            policy,
            overall.value,
            match_dicts,
            source={
                "filename": filename,
                "scanned_paths": result["scanned_paths"],
                "skipped": result["skipped"],
                "truncated": result["truncated"],
            },
        )
    )
    return {
        "scan_id": scan_id,
        "filename": filename,
        "policy": policy,
        "classification": overall.value,
        "scanned_paths": result["scanned_paths"],
        "skipped": result["skipped"],
        "truncated": result["truncated"],
        "matches": match_dicts,
    }


@celery_app.task(name="argus.poll_scheduled_scans")
def poll_scheduled_scans_task() -> None:
    _run_coro(_poll_scheduled_scans())


async def _poll_scheduled_scans() -> None:
    for schedule_id in await schedules.due_schedule_ids():
        # claim_schedule re-checks "still due" atomically at claim time, so a
        # row already claimed by an overlapping poll cycle (this task ran
        # long, or a second worker also polled) comes back None and is
        # simply skipped rather than fired twice.
        row = await schedules.claim_schedule(schedule_id)
        if row is not None:
            await _fire_schedule(row)


async def _fire_schedule(row: Dict[str, Any]) -> None:
    """Fires one due schedule by calling the exact same task-object `.delay()`
    + `jobs.record_job(...)` pair the manual async endpoints in api/main.py
    already use - so a scheduled firing shows up on the Jobs/History pages
    indistinguishably from a manually-submitted async scan, and there's no
    separate "schedule run log" to build or keep in sync."""
    scan_type = row["scan_type"]
    policy = row["policy"]
    config = row["config"]
    try:
        if scan_type == "s3":
            task = scan_s3_task.delay(config["bucket"], config["key"], policy)
            source = {"bucket": config["bucket"], "key": config["key"]}
        elif scan_type == "s3_prefix":
            max_objects = config.get("max_objects", 500)
            task = scan_s3_prefix_task.delay(config["bucket"], config.get("prefix", ""), max_objects, policy)
            source = {"bucket": config["bucket"], "prefix": config.get("prefix", ""), "max_objects": max_objects}
        elif scan_type == "db":
            dsn = crypto.decrypt_dsn(row["dsn_encrypted"])
            columns = config.get("columns")
            limit = config.get("limit", 1000)
            task = scan_db_task.delay(dsn, config["table"], columns, limit, policy)
            source = {"table": config["table"], "columns": columns}
        elif scan_type == "db_discover":
            dsn = crypto.decrypt_dsn(row["dsn_encrypted"])
            max_tables = config.get("max_tables", 100)
            limit = config.get("limit", 1000)
            task = scan_db_discover_task.delay(dsn, max_tables, limit, policy)
            source = {"max_tables": max_tables}
        elif scan_type == "file":
            content_b64 = base64.b64encode(row["file_content"]).decode("ascii")
            task = scan_file_task.delay(row["filename"] or "", content_b64, policy)
            source = {"filename": row["filename"] or ""}
        elif scan_type == "folder":
            path = config.get("path", "")
            max_files = config.get("max_files", 500)
            task = scan_folder_task.delay(path, max_files, policy)
            source = {"path": path, "max_files": max_files}
        else:
            raise ValueError(f"Unknown scheduled scan_type {scan_type!r}")
    except Exception as exc:
        await schedules.mark_run_result(row["id"], "error", str(exc), None)
        return

    await jobs.record_job(task.id, scan_type, policy, source=source)
    await schedules.mark_run_result(row["id"], "enqueued", None, task.id)
