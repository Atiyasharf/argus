import base64
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import asyncpg
from celery.result import AsyncResult
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, Security, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from api import custom_patterns, history, jobs, schedules, sessions, users
from api.auth import SESSION_COOKIE_NAME, api_key_header, api_key_valid, require_auth
from api.config import S3_ENDPOINT_URL, S3_REGION_NAME, SESSION_COOKIE_SECURE
from api.custom_patterns import InvalidCustomPattern
from api.schedules import InvalidSchedule
from api.users import InvalidUser
from api.tasks import celery_app, scan_db_task, scan_file_task, scan_s3_prefix_task, scan_s3_task
from engine.connectors import db as db_connector
from engine.connectors import file as file_connector
from engine.connectors import s3 as s3_connector
from engine.detectors import detect_all
from engine.detectors.base import Match
from engine.policy import Tier, classify_matches, load_policy_pack, overall_tier

app = FastAPI(title="Argus", description="Sensitive data classification engine")

# Uploaded file bytes travel through the Celery broker as a base64 task argument,
# so async file scans are capped well below the message-size territory that would
# bloat Redis - larger files should go through /scan/s3 or a future streaming path.
MAX_ASYNC_FILE_BYTES = 10 * 1024 * 1024


class ScanRequest(BaseModel):
    text: str


class MatchResponse(BaseModel):
    type: str
    text: str
    start: int
    end: int
    confidence: str
    sensitivity: str


class ScanResponse(BaseModel):
    scan_id: str
    policy: str
    classification: str
    matches: List[MatchResponse]


class FileScanResponse(BaseModel):
    scan_id: str
    filename: str
    policy: str
    classification: str
    matches: List[MatchResponse]


class S3ScanRequest(BaseModel):
    bucket: str
    key: str


class S3ScanResponse(BaseModel):
    scan_id: str
    bucket: str
    key: str
    policy: str
    classification: str
    matches: List[MatchResponse]


class S3PrefixScanRequest(BaseModel):
    bucket: str
    prefix: str = ""
    max_objects: int = Field(default=500, gt=0, le=5000)


class DbScanRequest(BaseModel):
    dsn: str
    table: str
    columns: Optional[List[str]] = None
    limit: int = Field(default=1000, gt=0, le=10000)


class DbMatchResponse(MatchResponse):
    column: str
    row: int


class DbScanResponse(BaseModel):
    scan_id: str
    table: str
    columns: List[str]
    rows_scanned: int
    policy: str
    classification: str
    matches: List[DbMatchResponse]


class JobResponse(BaseModel):
    job_id: str


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    result: Optional[dict] = None


class JobSummaryResponse(BaseModel):
    job_id: str
    scan_type: str
    policy: str
    source: dict
    submitted_at: str
    status: str
    result: Optional[dict] = None
    retried_from: Optional[str] = None


class JobListResponse(BaseModel):
    jobs: List[JobSummaryResponse]


class RetryJobResponse(BaseModel):
    job_id: str
    retried_from: str


class ScanHistorySummary(BaseModel):
    id: str
    scan_type: str
    mode: str
    policy: str
    classification: str
    match_count: int
    source: dict
    created_at: str


class ScanHistoryDetail(ScanHistorySummary):
    matches: List[dict]


class ScanHistoryListResponse(BaseModel):
    scans: List[ScanHistorySummary]


class CustomPatternRequest(BaseModel):
    name: str
    pattern: str
    tier: str


class CustomPatternUpdateRequest(BaseModel):
    # All optional - PATCH /patterns/{id} only changes whatever fields are
    # actually present, same "partial update" contract as
    # custom_patterns.update_pattern.
    name: Optional[str] = None
    pattern: Optional[str] = None
    tier: Optional[str] = None
    enabled: Optional[bool] = None


class CustomPatternResponse(BaseModel):
    id: str
    name: str
    pattern: str
    tier: str
    enabled: bool
    created_at: str


class CustomPatternListResponse(BaseModel):
    patterns: List[CustomPatternResponse]


class ScheduleCreateRequest(BaseModel):
    scan_type: str  # 'db' | 's3' | 's3_prefix' - file schedules use POST /schedules/file instead
    policy: str = "default"
    interval_minutes: int = Field(default=60, ge=5)
    # s3 / s3_prefix
    bucket: Optional[str] = None
    key: Optional[str] = None
    prefix: Optional[str] = None
    max_objects: Optional[int] = Field(default=None, gt=0, le=5000)
    # db - dsn is encrypted at rest (api/crypto.py) the moment this request is
    # handled, never stored or logged in plaintext.
    dsn: Optional[str] = None
    table: Optional[str] = None
    columns: Optional[List[str]] = None
    limit: Optional[int] = Field(default=None, gt=0, le=10000)


class ScheduleUpdateRequest(BaseModel):
    # Only these two are patchable - changing the underlying source means
    # delete + recreate, kept deliberately narrow (see api/schedules.py).
    enabled: Optional[bool] = None
    interval_minutes: Optional[int] = Field(default=None, ge=5)


class ScheduleResponse(BaseModel):
    id: str
    scan_type: str
    policy: str
    interval_minutes: int
    enabled: bool
    config: dict
    filename: Optional[str] = None
    last_run_at: Optional[str] = None
    # "enqueued"/"error" describe whether the *enqueue* succeeded, not
    # whether the scan itself did - see last_job_id to check the actual
    # outcome on the Jobs/History pages, same as any other async scan.
    last_run_status: Optional[str] = None
    last_run_error: Optional[str] = None
    last_job_id: Optional[str] = None
    next_run_at: str
    created_at: str


class ScheduleListResponse(BaseModel):
    schedules: List[ScheduleResponse]


class RegisterRequest(BaseModel):
    email: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str
    remember_me: bool = False


class UserResponse(BaseModel):
    id: str
    email: str
    created_at: str


class MeResponse(BaseModel):
    email: Optional[str] = None
    # "session" = a real logged-in user; "api_key" = authenticated via the
    # legacy shared X-API-Key; "open" = no user account exists on this
    # deployment yet, so nothing is required at all (see api/auth.py's
    # require_auth for why "open" is a real, intentional state and not a bug).
    auth_method: str


def _classify(
    matches: Sequence[Match], policy: str = "default", custom_tiers: Optional[Dict[str, Tier]] = None
) -> Tuple[List[Tier], Tier]:
    tiers = classify_matches(matches, policy=policy, custom_tiers=custom_tiers)
    return tiers, overall_tier(tiers)


def _match_dicts(
    matches: Sequence[Match], tiers: Sequence[Tier], extra: Optional[Callable[[Match], Dict[str, Any]]] = None
) -> List[Dict[str, Any]]:
    result = []
    for match, tier in zip(matches, tiers):
        entry = {
            "type": match.detector,
            "text": match.text,
            "start": match.start,
            "end": match.end,
            "confidence": match.confidence.value,
            "sensitivity": tier.value,
        }
        if extra is not None:
            entry.update(extra(match))
        result.append(entry)
    return result


def _validate_policy(policy: str) -> None:
    """Fail fast on an unknown policy pack name, before doing any scan work."""
    try:
        load_policy_pack(policy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/scan", response_model=ScanResponse, dependencies=[Depends(require_auth)])
async def scan(request: ScanRequest, policy: str = "default") -> ScanResponse:
    _validate_policy(policy)
    custom_defs, custom_tiers = await custom_patterns.load_active_patterns()
    matches = detect_all(request.text, custom_patterns=custom_defs)
    tiers, overall = _classify(matches, policy, custom_tiers)
    match_dicts = _match_dicts(matches, tiers)
    scan_id = str(uuid.uuid4())
    await history.record_scan(scan_id, "text", "sync", policy, overall.value, match_dicts, source={})
    return ScanResponse(
        scan_id=scan_id,
        policy=policy,
        classification=overall.value,
        matches=[MatchResponse(**d) for d in match_dicts],
    )


@app.post("/scan/file", response_model=FileScanResponse, dependencies=[Depends(require_auth)])
async def scan_file(file: UploadFile = File(...), policy: str = "default") -> FileScanResponse:
    _validate_policy(policy)
    content = await file.read()
    try:
        text = file_connector.extract_text(file.filename or "", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    custom_defs, custom_tiers = await custom_patterns.load_active_patterns()
    matches = detect_all(text, custom_patterns=custom_defs)
    tiers, overall = _classify(matches, policy, custom_tiers)
    match_dicts = _match_dicts(matches, tiers)
    scan_id = str(uuid.uuid4())
    await history.record_scan(
        scan_id, "file", "sync", policy, overall.value, match_dicts, source={"filename": file.filename or ""}
    )
    return FileScanResponse(
        scan_id=scan_id,
        filename=file.filename or "",
        policy=policy,
        classification=overall.value,
        matches=[MatchResponse(**d) for d in match_dicts],
    )


@app.post("/scan/file/async", response_model=JobResponse, dependencies=[Depends(require_auth)])
async def scan_file_async(file: UploadFile = File(...), policy: str = "default") -> JobResponse:
    content = await file.read()
    if len(content) > MAX_ASYNC_FILE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"File is {len(content)} bytes, exceeds the {MAX_ASYNC_FILE_BYTES}-byte async scan limit",
        )
    _validate_policy(policy)
    content_b64 = base64.b64encode(content).decode("ascii")
    task = scan_file_task.delay(file.filename or "", content_b64, policy)
    await jobs.record_job(task.id, "file", policy, source={"filename": file.filename or ""})
    return JobResponse(job_id=task.id)


@app.post("/scan/s3", response_model=S3ScanResponse, dependencies=[Depends(require_auth)])
async def scan_s3(request: S3ScanRequest, policy: str = "default") -> S3ScanResponse:
    # `async def`, with the blocking boto3 call explicitly pushed onto a thread via
    # run_in_threadpool - boto3 itself has no async client, so this is the one part
    # of the endpoint that would otherwise stall the event loop. Everything else
    # (including the history write) runs directly on the loop, which is what lets
    # it share the same connection pool as every other endpoint (see api/db.py) -
    # a plain `def` here would run in FastAPI's threadpool with no event loop of
    # its own, needing a fresh one (and thus a fresh, unshared pool) per call.
    _validate_policy(policy)
    try:
        text = await run_in_threadpool(
            s3_connector.fetch_object_text,
            request.bucket,
            request.key,
            endpoint_url=S3_ENDPOINT_URL,
            region_name=S3_REGION_NAME,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    custom_defs, custom_tiers = await custom_patterns.load_active_patterns()
    matches = detect_all(text, custom_patterns=custom_defs)
    tiers, overall = _classify(matches, policy, custom_tiers)
    match_dicts = _match_dicts(matches, tiers)
    scan_id = str(uuid.uuid4())
    await history.record_scan(
        scan_id,
        "s3",
        "sync",
        policy,
        overall.value,
        match_dicts,
        source={"bucket": request.bucket, "key": request.key},
    )
    return S3ScanResponse(
        scan_id=scan_id,
        bucket=request.bucket,
        key=request.key,
        policy=policy,
        classification=overall.value,
        matches=[MatchResponse(**d) for d in match_dicts],
    )


@app.post("/scan/s3/async", response_model=JobResponse, dependencies=[Depends(require_auth)])
async def scan_s3_async(request: S3ScanRequest, policy: str = "default") -> JobResponse:
    _validate_policy(policy)
    task = scan_s3_task.delay(request.bucket, request.key, policy)
    await jobs.record_job(task.id, "s3", policy, source={"bucket": request.bucket, "key": request.key})
    return JobResponse(job_id=task.id)


@app.post("/scan/s3/prefix/async", response_model=JobResponse, dependencies=[Depends(require_auth)])
async def scan_s3_prefix_async(request: S3PrefixScanRequest, policy: str = "default") -> JobResponse:
    # Async only: scanning a whole prefix is exactly the kind of work the queue
    # exists for, and /scan/s3 stays simple for the single-object case.
    _validate_policy(policy)
    task = scan_s3_prefix_task.delay(request.bucket, request.prefix, request.max_objects, policy)
    await jobs.record_job(
        task.id,
        "s3_prefix",
        policy,
        source={"bucket": request.bucket, "prefix": request.prefix, "max_objects": request.max_objects},
    )
    return JobResponse(job_id=task.id)


@app.post("/scan/db", response_model=DbScanResponse, dependencies=[Depends(require_auth)])
async def scan_db(request: DbScanRequest, policy: str = "default") -> DbScanResponse:
    try:
        db_connector.validate_identifier(request.table)
        for column in request.columns or []:
            db_connector.validate_identifier(column)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _validate_policy(policy)

    custom_defs, custom_tiers = await custom_patterns.load_active_patterns()

    try:
        conn = await asyncpg.connect(request.dsn)
    except Exception:
        # Deliberately generic: asyncpg exceptions can echo connection details, and the
        # DSN carries credentials, so we don't forward driver internals to the caller.
        raise HTTPException(status_code=400, detail="Could not connect to the database with the given DSN.")

    try:
        matches, rows_scanned, columns = await db_connector.scan_table(
            conn, request.table, request.columns, request.limit, custom_defs
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Scan failed: {exc}") from exc
    finally:
        await conn.close()

    tiers, overall = _classify(matches, policy, custom_tiers)
    match_dicts = _match_dicts(matches, tiers, extra=lambda m: {"column": m.metadata["column"], "row": m.metadata["row"]})
    scan_id = str(uuid.uuid4())
    await history.record_scan(
        scan_id,
        "db",
        "sync",
        policy,
        overall.value,
        match_dicts,
        source={"table": request.table, "columns": columns, "rows_scanned": rows_scanned},
    )
    return DbScanResponse(
        scan_id=scan_id,
        table=request.table,
        columns=columns,
        rows_scanned=rows_scanned,
        policy=policy,
        classification=overall.value,
        matches=[DbMatchResponse(**d) for d in match_dicts],
    )


@app.post("/scan/db/async", response_model=JobResponse, dependencies=[Depends(require_auth)])
async def scan_db_async(request: DbScanRequest, policy: str = "default") -> JobResponse:
    try:
        db_connector.validate_identifier(request.table)
        for column in request.columns or []:
            db_connector.validate_identifier(column)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _validate_policy(policy)

    task = scan_db_task.delay(request.dsn, request.table, request.columns, request.limit, policy)
    # No DSN in source, same convention as history.record_scan's DB source metadata.
    await jobs.record_job(task.id, "db", policy, source={"table": request.table, "columns": request.columns})
    return JobResponse(job_id=task.id)


def _job_result_summary(result: AsyncResult) -> Optional[dict]:
    """A trimmed version of what GET /jobs/{id} returns - classification and a
    match count instead of the full matches array, since a list view showing many
    jobs at once shouldn't pull every match's metadata over the wire just to render
    a status pill."""
    if not result.ready():
        return None
    if not result.successful():
        return {"error": str(result.result)}
    payload = result.result
    if isinstance(payload, dict) and "error" in payload:
        return {"error": payload["error"]}
    if isinstance(payload, dict):
        return {"classification": payload.get("classification"), "match_count": len(payload.get("matches", []))}
    return None


def _job_has_failed(result: AsyncResult) -> bool:
    """True for both ways a job can fail: an actual Celery-level FAILURE, or a
    task that ran to completion but caught an expected error internally (bad
    DSN, missing S3 key, ...) - see _job_result_summary above."""
    summary = _job_result_summary(result)
    return summary is not None and "error" in summary


# Only scan types whose full input is recoverable from what jobs.record_job
# actually stored can be retried. File scans never persist the uploaded
# bytes (only the filename), and DB scans never persist the DSN (it carries
# credentials) - both deliberate, and both mean there's nothing here to
# replay. S3/S3-prefix need no credentials (server-side config) and their
# stored source (bucket/key or bucket/prefix/max_objects) is the complete
# original request.
_RETRYABLE_SCAN_TYPES = {"s3", "s3_prefix"}


@app.post("/jobs/{job_id}/retry", response_model=RetryJobResponse, dependencies=[Depends(require_auth)])
async def retry_job(job_id: str) -> RetryJobResponse:
    try:
        uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid job id: {job_id!r}")

    row = await jobs.get_job(job_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"No submitted job found with id {job_id!r}")

    if not _job_has_failed(AsyncResult(job_id, app=celery_app)):
        raise HTTPException(status_code=400, detail="This job hasn't failed (or hasn't finished yet) - nothing to retry.")

    scan_type = row["scan_type"]
    policy = row["policy"]
    source = row["source"]
    _validate_policy(policy)

    if scan_type not in _RETRYABLE_SCAN_TYPES:
        culprit = "the uploaded file content" if scan_type == "file" else "the database DSN"
        raise HTTPException(
            status_code=400,
            detail=(
                f"Retry isn't supported for {scan_type!r} jobs - {culprit} is never persisted, by "
                f"design. Resubmit with the original input via POST /scan/{scan_type}/async instead."
            ),
        )

    if scan_type == "s3":
        task = scan_s3_task.delay(source["bucket"], source["key"], policy)
        new_source = {"bucket": source["bucket"], "key": source["key"]}
    else:
        max_objects = source.get("max_objects", 500)
        task = scan_s3_prefix_task.delay(source["bucket"], source["prefix"], max_objects, policy)
        new_source = {"bucket": source["bucket"], "prefix": source["prefix"], "max_objects": max_objects}

    await jobs.record_job(task.id, scan_type, policy, source=new_source, retried_from=job_id)
    return RetryJobResponse(job_id=task.id, retried_from=job_id)


@app.get("/jobs", response_model=JobListResponse, dependencies=[Depends(require_auth)])
async def list_jobs(limit: int = 50) -> JobListResponse:
    limit = max(1, min(limit, 200))
    rows = await jobs.list_jobs(limit=limit)
    summaries = []
    for row in rows:
        result = AsyncResult(row["id"], app=celery_app)
        summaries.append(
            JobSummaryResponse(
                job_id=row["id"],
                scan_type=row["scan_type"],
                policy=row["policy"],
                source=row["source"],
                submitted_at=row["submitted_at"],
                status=result.status.lower(),
                result=_job_result_summary(result),
                retried_from=row.get("retried_from"),
            )
        )
    return JobListResponse(jobs=summaries)


@app.get("/jobs/{job_id}", response_model=JobStatusResponse, dependencies=[Depends(require_auth)])
def get_job(job_id: str) -> JobStatusResponse:
    result = AsyncResult(job_id, app=celery_app)
    status = result.status.lower()

    payload = None
    if result.ready():
        payload = result.result if result.successful() else {"error": str(result.result)}

    return JobStatusResponse(job_id=job_id, status=status, result=payload)


@app.get("/scans", response_model=ScanHistoryListResponse, dependencies=[Depends(require_auth)])
async def list_scan_history(limit: int = 50, scan_type: Optional[str] = None) -> ScanHistoryListResponse:
    limit = max(1, min(limit, 200))
    rows = await history.list_scans(limit=limit, scan_type=scan_type)
    return ScanHistoryListResponse(scans=[ScanHistorySummary(**row) for row in rows])


@app.get("/scans/{scan_id}", response_model=ScanHistoryDetail, dependencies=[Depends(require_auth)])
async def get_scan_history(scan_id: str) -> ScanHistoryDetail:
    try:
        uuid.UUID(scan_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid scan id: {scan_id!r}")

    row = await history.get_scan(scan_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"No scan found with id {scan_id!r}")
    return ScanHistoryDetail(**row)


@app.delete("/scans/{scan_id}", dependencies=[Depends(require_auth)])
async def delete_scan_history(scan_id: str) -> dict:
    try:
        uuid.UUID(scan_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid scan id: {scan_id!r}")

    deleted = await history.delete_scan(scan_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No scan found with id {scan_id!r}")
    return {"deleted": True, "id": scan_id}


@app.post("/patterns", response_model=CustomPatternResponse, dependencies=[Depends(require_auth)])
async def create_custom_pattern(request: CustomPatternRequest) -> CustomPatternResponse:
    try:
        row = await custom_patterns.create_pattern(request.name, request.pattern, request.tier)
    except InvalidCustomPattern as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return CustomPatternResponse(**row)


@app.get("/patterns", response_model=CustomPatternListResponse, dependencies=[Depends(require_auth)])
async def list_custom_patterns() -> CustomPatternListResponse:
    rows = await custom_patterns.list_patterns()
    return CustomPatternListResponse(patterns=[CustomPatternResponse(**row) for row in rows])


@app.patch("/patterns/{pattern_id}", response_model=CustomPatternResponse, dependencies=[Depends(require_auth)])
async def update_custom_pattern(pattern_id: str, request: CustomPatternUpdateRequest) -> CustomPatternResponse:
    try:
        uuid.UUID(pattern_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid pattern id: {pattern_id!r}")

    try:
        row = await custom_patterns.update_pattern(
            pattern_id,
            name=request.name,
            pattern=request.pattern,
            tier=request.tier,
            enabled=request.enabled,
        )
    except InvalidCustomPattern as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if row is None:
        raise HTTPException(status_code=404, detail=f"No pattern found with id {pattern_id!r}")
    return CustomPatternResponse(**row)


@app.delete("/patterns/{pattern_id}", dependencies=[Depends(require_auth)])
async def delete_custom_pattern(pattern_id: str) -> dict:
    try:
        uuid.UUID(pattern_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid pattern id: {pattern_id!r}")

    deleted = await custom_patterns.delete_pattern(pattern_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No pattern found with id {pattern_id!r}")
    return {"deleted": True, "id": pattern_id}


@app.post("/schedules", response_model=ScheduleResponse, dependencies=[Depends(require_auth)])
async def create_schedule(request: ScheduleCreateRequest) -> ScheduleResponse:
    if request.scan_type not in ("db", "s3", "s3_prefix"):
        raise HTTPException(
            status_code=400,
            detail="scan_type must be 'db', 's3', or 's3_prefix' here - use POST /schedules/file for file schedules",
        )

    if request.scan_type == "db":
        try:
            db_connector.validate_identifier(request.table or "")
            for column in request.columns or []:
                db_connector.validate_identifier(column)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        config = {"table": request.table, "columns": request.columns, "limit": request.limit or 1000}
    elif request.scan_type == "s3":
        config = {"bucket": request.bucket, "key": request.key}
    else:  # s3_prefix
        config = {
            "bucket": request.bucket,
            "prefix": request.prefix or "",
            "max_objects": request.max_objects or 500,
        }

    try:
        row = await schedules.create_schedule(
            request.scan_type, request.policy, request.interval_minutes, config, dsn=request.dsn
        )
    except InvalidSchedule as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ScheduleResponse(**row)


@app.post("/schedules/file", response_model=ScheduleResponse, dependencies=[Depends(require_auth)])
async def create_file_schedule(
    file: UploadFile = File(...),
    policy: str = Form("default"),
    interval_minutes: int = Form(...),
) -> ScheduleResponse:
    content = await file.read()
    if len(content) > MAX_ASYNC_FILE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"File is {len(content)} bytes, exceeds the {MAX_ASYNC_FILE_BYTES}-byte schedule limit",
        )
    try:
        row = await schedules.create_schedule(
            "file",
            policy,
            interval_minutes,
            config={},
            file_content=content,
            filename=file.filename or "",
            file_content_type=file.content_type,
        )
    except InvalidSchedule as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ScheduleResponse(**row)


@app.get("/schedules", response_model=ScheduleListResponse, dependencies=[Depends(require_auth)])
async def list_schedules() -> ScheduleListResponse:
    rows = await schedules.list_schedules()
    return ScheduleListResponse(schedules=[ScheduleResponse(**row) for row in rows])


@app.get("/schedules/{schedule_id}", response_model=ScheduleResponse, dependencies=[Depends(require_auth)])
async def get_schedule(schedule_id: str) -> ScheduleResponse:
    try:
        uuid.UUID(schedule_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid schedule id: {schedule_id!r}")
    row = await schedules.get_schedule(schedule_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"No schedule found with id {schedule_id!r}")
    return ScheduleResponse(**row)


@app.patch("/schedules/{schedule_id}", response_model=ScheduleResponse, dependencies=[Depends(require_auth)])
async def update_schedule(schedule_id: str, request: ScheduleUpdateRequest) -> ScheduleResponse:
    try:
        uuid.UUID(schedule_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid schedule id: {schedule_id!r}")
    try:
        row = await schedules.update_schedule(
            schedule_id, enabled=request.enabled, interval_minutes=request.interval_minutes
        )
    except InvalidSchedule as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if row is None:
        raise HTTPException(status_code=404, detail=f"No schedule found with id {schedule_id!r}")
    return ScheduleResponse(**row)


@app.delete("/schedules/{schedule_id}", dependencies=[Depends(require_auth)])
async def delete_schedule(schedule_id: str) -> dict:
    try:
        uuid.UUID(schedule_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid schedule id: {schedule_id!r}")
    deleted = await schedules.delete_schedule(schedule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No schedule found with id {schedule_id!r}")
    return {"deleted": True, "id": schedule_id}


# --- Auth (api/users.py, api/sessions.py) ---
#
# These four routes deliberately do NOT all share the same auth treatment:
# register reuses require_auth itself (bootstrap-or-logged-in falls out of
# its existing three-way check for free - see api/auth.py), while
# login/logout/me each have their own inline logic, since a caller hitting
# any of them is, by definition, not yet (or no longer) authenticated.


@app.post("/auth/register", response_model=UserResponse, dependencies=[Depends(require_auth)])
async def register(request: RegisterRequest) -> UserResponse:
    try:
        row = await users.create_user(request.email, request.password)
    except InvalidUser as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return UserResponse(**row)


@app.post("/auth/login", response_model=UserResponse)
async def login(request: LoginRequest, response: Response) -> UserResponse:
    user = await users.authenticate_user(request.email, request.password)
    if user is None:
        # Deliberately identical for "no such email" and "wrong password" -
        # see users.authenticate_user's docstring for the timing-safety half
        # of this same guarantee.
        raise HTTPException(status_code=401, detail="Invalid email or password")

    session_id = await sessions.create_session(user["id"], request.remember_me)
    max_age = (
        sessions.REMEMBER_ME_DAYS * 86400 if request.remember_me else sessions.DEFAULT_SESSION_HOURS * 3600
    )
    response.set_cookie(
        SESSION_COOKIE_NAME,
        session_id,
        max_age=max_age,
        httponly=True,
        secure=SESSION_COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    return UserResponse(**user)


@app.post("/auth/logout")
async def logout(request: Request, response: Response) -> dict:
    # No-op (never errors) if the cookie is missing or already invalid - a
    # logout call should always succeed from the caller's point of view.
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if session_id:
        await sessions.delete_session(session_id)
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return {"logged_out": True}


@app.get("/auth/me", response_model=MeResponse)
async def me(request: Request, key: Optional[str] = Security(api_key_header)) -> MeResponse:
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if session_id:
        user = await sessions.get_user_for_session(session_id)
        if user is not None:
            return MeResponse(email=user["email"], auth_method="session")

    if api_key_valid(key):
        return MeResponse(email=None, auth_method="api_key")

    if not await sessions.any_user_exists():
        return MeResponse(email=None, auth_method="open")

    raise HTTPException(status_code=401, detail="Not authenticated")
