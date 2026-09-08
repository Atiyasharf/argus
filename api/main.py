import base64
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from celery.result import AsyncResult
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from api import audit, backup, custom_patterns, custom_policies, false_positives, history, integrations, jobs, schedules
from api.auth import get_optional_principal, require_api_key, require_role
from api.config import LOCAL_SCAN_ROOT, S3_ENDPOINT_URL, S3_REGION_NAME
from api.custom_patterns import InvalidCustomPattern
from api.custom_policies import InvalidCustomPolicy
from api.integrations import InvalidIntegration
from api.schedules import InvalidSchedule
from api.tasks import (
    celery_app,
    scan_archive_task,
    scan_db_discover_task,
    scan_db_task,
    scan_file_task,
    scan_folder_task,
    scan_folder_upload_task,
    scan_s3_prefix_task,
    scan_s3_task,
)
from engine.connectors import archive as archive_connector
from engine.connectors import db as db_connector
from engine.connectors import db_dispatch
from engine.connectors import file as file_connector
from engine.connectors import s3 as s3_connector
from engine.detectors import detect_all
from engine.detectors.base import Match
from engine.policy import Tier, classify_matches, list_builtin_packs, load_policy_pack, overall_tier

app = FastAPI(title="Argus", description="Sensitive data classification engine")

# Uploaded file bytes travel through the Celery broker as a base64 task argument,
# so async file scans are capped well below the message-size territory that would
# bloat Redis - larger files should go through /scan/s3 or a future streaming path.
MAX_ASYNC_FILE_BYTES = 10 * 1024 * 1024

# Same reasoning as MAX_ASYNC_FILE_BYTES, sized for "a whole folder of files"
# instead of one - the *total* size across every file in the upload, checked
# incrementally as each part is read rather than after the fact, so an
# oversized upload 400s without ever fully buffering in memory.
MAX_ASYNC_FOLDER_UPLOAD_BYTES = 100 * 1024 * 1024

# The archive itself, compressed, before any member is ever decompressed -
# a coarse first gate, not the real defense against a decompression bomb
# (that's engine/connectors/archive.py's own per-member and total-uncompressed
# caps, applied inside scan_archive_task once this endpoint has already
# accepted the upload).
MAX_ASYNC_ARCHIVE_BYTES = 50 * 1024 * 1024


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


class DbDiscoverScanRequest(BaseModel):
    dsn: str
    max_tables: int = Field(default=100, gt=0, le=1000)
    limit: int = Field(default=1000, gt=0, le=10000)


class FolderScanRequest(BaseModel):
    # Relative to LOCAL_SCAN_ROOT (api/config.py) - never an absolute path,
    # even if one is given (see folder.resolve_scan_path). "" (default) means
    # the whole configured root.
    path: str = ""
    max_files: int = Field(default=500, gt=0, le=5000)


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
    triggered_by: Optional[str] = None


class ScanHistoryDetail(ScanHistorySummary):
    matches: List[dict]


class ScanHistoryListResponse(BaseModel):
    scans: List[ScanHistorySummary]


class TierCounts(BaseModel):
    restricted: int
    confidential: int
    internal: int
    public: int


class DataMapEntry(BaseModel):
    source_kind: str
    source_key: str
    classification: str
    last_scanned_at: str
    scan_count: int
    latest_scan_id: str


class DataMapResponse(BaseModel):
    sources: List[DataMapEntry]


class ScanHistoryStatsResponse(BaseModel):
    total: int
    restricted: int
    confidential: int
    internal: int
    public: int
    # Per-scan counts above are each scan's single highest-tier match - a
    # 500-record file with one restricted hit counts entirely as restricted
    # there, hiding whatever confidential/internal/public matches it also
    # has. match_totals counts individual matches instead, regardless of
    # which scan they came from or what that scan's own rollup was.
    match_totals: TierCounts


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
    scan_type: str  # 'db' | 'db_discover' | 's3' | 's3_prefix' | 'folder' - file schedules use POST /schedules/file instead
    policy: str = "default"
    interval_minutes: int = Field(default=60, ge=5)
    # s3 / s3_prefix
    bucket: Optional[str] = None
    key: Optional[str] = None
    prefix: Optional[str] = None
    max_objects: Optional[int] = Field(default=None, gt=0, le=5000)
    # db / db_discover - dsn is encrypted at rest (api/crypto.py) the moment
    # this request is handled, never stored or logged in plaintext.
    dsn: Optional[str] = None
    table: Optional[str] = None
    columns: Optional[List[str]] = None
    limit: Optional[int] = Field(default=None, gt=0, le=10000)
    # db_discover only
    max_tables: Optional[int] = Field(default=None, gt=0, le=1000)
    # folder only - relative to LOCAL_SCAN_ROOT, same as POST /scan/folder/async
    path: Optional[str] = None
    max_files: Optional[int] = Field(default=None, gt=0, le=5000)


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


class IntegrationCreateRequest(BaseModel):
    name: str


class IntegrationResponse(BaseModel):
    id: str
    name: str
    created_at: str
    last_used_at: Optional[str] = None
    revoked: bool


class IntegrationCreatedResponse(IntegrationResponse):
    # Only ever populated on the response to the create call itself - the
    # plaintext key is never stored (see api/integrations.py) and can't be
    # retrieved again after this.
    api_key: str


class IntegrationListResponse(BaseModel):
    integrations: List[IntegrationResponse]


class CustomPolicyCreateRequest(BaseModel):
    name: str
    tiers: Dict[str, str] = {}


class CustomPolicyUpdateRequest(BaseModel):
    name: Optional[str] = None
    tiers: Optional[Dict[str, str]] = None


class CustomPolicyResponse(BaseModel):
    id: str
    name: str
    tiers: Dict[str, str]
    created_at: str


class CustomPolicyListResponse(BaseModel):
    policies: List[CustomPolicyResponse]


class DetectorTypesResponse(BaseModel):
    detector_types: List[str]


class PolicyPackInfoResponse(BaseModel):
    name: str
    description: str
    tiers: Dict[str, str]


class PolicyPackListResponse(BaseModel):
    packs: List[PolicyPackInfoResponse]


class FalsePositiveCreateRequest(BaseModel):
    scan_id: str
    # Position within that scan's `matches` array (see history.ScanHistoryDetail)
    # - the only stable way to name "this specific match", since matches have
    # no id of their own.
    match_index: int = Field(ge=0)


class FalsePositiveResponse(BaseModel):
    id: str
    scan_id: str
    match_index: int
    detector_type: str
    confidence: str
    flagged_by: Optional[str] = None
    created_at: str


class FalsePositiveListResponse(BaseModel):
    false_positives: List[FalsePositiveResponse]


class AuditLogEntryResponse(BaseModel):
    id: str
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    actor: Optional[str] = None
    details: Dict[str, Any]
    created_at: str


class AuditLogListResponse(BaseModel):
    entries: List[AuditLogEntryResponse]


def _actor_from_principal(principal: Optional[dict]) -> str:
    # Same derivation POST /false-positives already uses for flagged_by -
    # email for a Keycloak login, the integration's name for an integration
    # key, "api-key" for the shared key (or no bearer/integration credential
    # at all).
    if principal and principal.get("email"):
        return principal["email"]
    if principal and principal.get("integration"):
        return principal["integration"]
    return "api-key"


class RestoreItemResult(BaseModel):
    created: int
    skipped: int
    errors: List[str]


class RestoreBackupResponse(BaseModel):
    patterns: RestoreItemResult
    policies: RestoreItemResult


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


async def _resolve_policy(policy: str) -> Tuple[str, Dict[str, Tier]]:
    """Fails fast on an unknown policy pack name, before doing any scan work.
    Returns (base_pack_name, extra_custom_tiers): base_pack_name is always a
    real YAML pack ("default" when `policy` is a custom, DB-backed policy -
    see api/custom_policies.py); extra_custom_tiers is that custom policy's
    own (possibly partial) tiers dict to merge into custom_tiers, empty for a
    built-in pack. The engine itself (engine/policy.py) never needs to know a
    custom policy exists - custom_tiers is already its extension point,
    previously only ever populated from custom *pattern* tiers."""
    try:
        load_policy_pack(policy)
        return policy, {}
    except ValueError:
        custom_tiers = await custom_policies.get_policy_tiers(policy)
        if custom_tiers is None:
            raise HTTPException(status_code=400, detail=f"Unknown policy pack: {policy!r}")
        return "default", custom_tiers


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/scan", response_model=ScanResponse)
async def scan(
    request: ScanRequest,
    policy: str = "default",
    principal: Optional[dict] = Depends(require_role("admin")),
) -> ScanResponse:
    # The one endpoint migrated to Keycloak role enforcement so far (see
    # claude_code_user_management_prompt.md) - require_role("admin") replaces
    # require_api_key here specifically, with no "open by default" fallback,
    # since demonstrating real enforcement is the point of this slice. Every
    # other scan-submission endpoint is unchanged this pass.
    base_policy, policy_tiers = await _resolve_policy(policy)
    custom_defs, pattern_tiers = await custom_patterns.load_active_patterns()
    matches = detect_all(request.text, custom_patterns=custom_defs)
    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
    match_dicts = _match_dicts(matches, tiers)
    scan_id = str(uuid.uuid4())
    if principal and principal.get("email"):
        triggered_by = principal["email"]
    elif principal and principal.get("integration"):
        triggered_by = principal["integration"]
    else:
        triggered_by = "api-key"
    await history.record_scan(
        scan_id, "text", "sync", policy, overall.value, match_dicts, source={}, triggered_by=triggered_by
    )
    return ScanResponse(
        scan_id=scan_id,
        policy=policy,
        classification=overall.value,
        matches=[MatchResponse(**d) for d in match_dicts],
    )


@app.post("/scan/file", response_model=FileScanResponse, dependencies=[Depends(require_api_key)])
async def scan_file(file: UploadFile = File(...), policy: str = "default") -> FileScanResponse:
    base_policy, policy_tiers = await _resolve_policy(policy)
    content = await file.read()
    try:
        text = file_connector.extract_text(file.filename or "", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    custom_defs, pattern_tiers = await custom_patterns.load_active_patterns()
    matches = detect_all(text, custom_patterns=custom_defs)
    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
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


@app.post("/scan/file/async", response_model=JobResponse, dependencies=[Depends(require_api_key)])
async def scan_file_async(file: UploadFile = File(...), policy: str = "default") -> JobResponse:
    content = await file.read()
    if len(content) > MAX_ASYNC_FILE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"File is {len(content)} bytes, exceeds the {MAX_ASYNC_FILE_BYTES}-byte async scan limit",
        )
    await _resolve_policy(policy)
    content_b64 = base64.b64encode(content).decode("ascii")
    task = scan_file_task.delay(file.filename or "", content_b64, policy)
    await jobs.record_job(task.id, "file", policy, source={"filename": file.filename or ""})
    return JobResponse(job_id=task.id)


@app.post("/scan/s3", response_model=S3ScanResponse, dependencies=[Depends(require_api_key)])
async def scan_s3(request: S3ScanRequest, policy: str = "default") -> S3ScanResponse:
    # `async def`, with the blocking boto3 call explicitly pushed onto a thread via
    # run_in_threadpool - boto3 itself has no async client, so this is the one part
    # of the endpoint that would otherwise stall the event loop. Everything else
    # (including the history write) runs directly on the loop, which is what lets
    # it share the same connection pool as every other endpoint (see api/db.py) -
    # a plain `def` here would run in FastAPI's threadpool with no event loop of
    # its own, needing a fresh one (and thus a fresh, unshared pool) per call.
    base_policy, policy_tiers = await _resolve_policy(policy)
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

    custom_defs, pattern_tiers = await custom_patterns.load_active_patterns()
    matches = detect_all(text, custom_patterns=custom_defs)
    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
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


@app.post("/scan/s3/async", response_model=JobResponse, dependencies=[Depends(require_api_key)])
async def scan_s3_async(request: S3ScanRequest, policy: str = "default") -> JobResponse:
    await _resolve_policy(policy)
    task = scan_s3_task.delay(request.bucket, request.key, policy)
    await jobs.record_job(task.id, "s3", policy, source={"bucket": request.bucket, "key": request.key})
    return JobResponse(job_id=task.id)


@app.post("/scan/s3/prefix/async", response_model=JobResponse, dependencies=[Depends(require_api_key)])
async def scan_s3_prefix_async(request: S3PrefixScanRequest, policy: str = "default") -> JobResponse:
    # Async only: scanning a whole prefix is exactly the kind of work the queue
    # exists for, and /scan/s3 stays simple for the single-object case.
    await _resolve_policy(policy)
    task = scan_s3_prefix_task.delay(request.bucket, request.prefix, request.max_objects, policy)
    await jobs.record_job(
        task.id,
        "s3_prefix",
        policy,
        source={"bucket": request.bucket, "prefix": request.prefix, "max_objects": request.max_objects},
    )
    return JobResponse(job_id=task.id)


@app.post("/scan/folder/async", response_model=JobResponse, dependencies=[Depends(require_api_key)])
async def scan_folder_async(request: FolderScanRequest, policy: str = "default") -> JobResponse:
    # Async only, same reasoning as /scan/s3/prefix/async - scanning an
    # unknown number of files is exactly the kind of work the queue exists
    # for. Disabled unless LOCAL_SCAN_ROOT is configured (see api/config.py) -
    # checked here, before enqueueing, so a misconfigured deployment gets an
    # immediate clear 400 instead of a job that fails asynchronously.
    if not LOCAL_SCAN_ROOT:
        raise HTTPException(
            status_code=400,
            detail="Local folder scanning is disabled - the server has no LOCAL_SCAN_ROOT configured.",
        )
    await _resolve_policy(policy)
    task = scan_folder_task.delay(request.path, request.max_files, policy)
    await jobs.record_job(task.id, "folder", policy, source={"path": request.path, "max_files": request.max_files})
    return JobResponse(job_id=task.id)


@app.post("/scan/folder-upload/async", response_model=JobResponse, dependencies=[Depends(require_api_key)])
async def scan_folder_upload_async(
    files: List[UploadFile] = File(...),
    policy: str = "default",
    max_files: int = Query(default=500, gt=0, le=5000),
) -> JobResponse:
    # The browser-upload alternative to /scan/folder/async - no LOCAL_SCAN_ROOT
    # needed, since the caller sends the folder's files directly rather than
    # naming a path the server already has access to. Always async, same
    # reasoning as every other "unknown number of items" scan.
    if not files:
        raise HTTPException(status_code=400, detail="No files were uploaded")
    await _resolve_policy(policy)

    total_bytes = 0
    files_b64: List[List[str]] = []
    for f in files:
        content = await f.read()
        total_bytes += len(content)
        if total_bytes > MAX_ASYNC_FOLDER_UPLOAD_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"Uploaded folder exceeds the {MAX_ASYNC_FOLDER_UPLOAD_BYTES}-byte total scan limit",
            )
        files_b64.append([f.filename or "", base64.b64encode(content).decode("ascii")])

    task = scan_folder_upload_task.delay(files_b64, max_files, policy)
    await jobs.record_job(task.id, "folder_upload", policy, source={"file_count": len(files)})
    return JobResponse(job_id=task.id)


@app.post("/scan/archive/async", response_model=JobResponse, dependencies=[Depends(require_api_key)])
async def scan_archive_async(
    file: UploadFile = File(...),
    policy: str = "default",
    max_files: int = Query(default=500, gt=0, le=5000),
) -> JobResponse:
    # Always async, same "unknown number of items" reasoning as
    # /scan/folder-upload/async and /scan/s3/prefix/async. The archive
    # format itself (.zip/.tar/.tar.gz/.tgz/.gz/.7z) is validated here before
    # enqueueing, same as identifier validation on /scan/db/async - a fast,
    # synchronous 400 rather than a job that fails asynchronously.
    filename = file.filename or ""
    try:
        archive_connector.validate_archive_filename(filename)
    except archive_connector.UnsupportedArchiveType as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    content = await file.read()
    if len(content) > MAX_ASYNC_ARCHIVE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"Archive is {len(content)} bytes, exceeds the {MAX_ASYNC_ARCHIVE_BYTES}-byte async scan limit",
        )
    await _resolve_policy(policy)

    content_b64 = base64.b64encode(content).decode("ascii")
    task = scan_archive_task.delay(filename, content_b64, max_files, policy)
    await jobs.record_job(task.id, "archive", policy, source={"filename": filename})
    return JobResponse(job_id=task.id)


@app.post("/scan/db", response_model=DbScanResponse, dependencies=[Depends(require_api_key)])
async def scan_db(request: DbScanRequest, policy: str = "default") -> DbScanResponse:
    try:
        db_connector.validate_identifier(request.table)
        for column in request.columns or []:
            db_connector.validate_identifier(column)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    base_policy, policy_tiers = await _resolve_policy(policy)

    custom_defs, pattern_tiers = await custom_patterns.load_active_patterns()

    try:
        matches, rows_scanned, columns = await db_dispatch.scan_database(
            request.dsn, request.table, request.columns, request.limit, custom_defs
        )
    except db_dispatch.UnsupportedDatabaseScheme as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except db_dispatch.DatabaseConnectionError:
        # Deliberately generic: a raw driver exception can echo connection details, and the
        # DSN carries credentials, so we don't forward driver internals to the caller.
        raise HTTPException(status_code=400, detail="Could not connect to the database with the given DSN.")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Scan failed: {exc}") from exc

    tiers, overall = _classify(matches, base_policy, {**policy_tiers, **pattern_tiers})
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


@app.post("/scan/db/async", response_model=JobResponse, dependencies=[Depends(require_api_key)])
async def scan_db_async(request: DbScanRequest, policy: str = "default") -> JobResponse:
    try:
        db_connector.validate_identifier(request.table)
        for column in request.columns or []:
            db_connector.validate_identifier(column)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await _resolve_policy(policy)

    task = scan_db_task.delay(request.dsn, request.table, request.columns, request.limit, policy)
    # No DSN in source, same convention as history.record_scan's DB source metadata.
    await jobs.record_job(task.id, "db", policy, source={"table": request.table, "columns": request.columns})
    return JobResponse(job_id=task.id)


@app.post("/scan/db/discover/async", response_model=JobResponse, dependencies=[Depends(require_api_key)])
async def scan_db_discover_async(request: DbDiscoverScanRequest, policy: str = "default") -> JobResponse:
    # Async only, same reasoning as /scan/s3/prefix/async - scanning every
    # table in a database (unknown count, unlike a single named table) is
    # exactly the kind of work the queue exists for. No identifier validation
    # needed up front here: unlike /scan/db, the caller never names a table -
    # every table name comes from the database's own catalog, discovered
    # server-side, so there's no caller-supplied identifier to check.
    await _resolve_policy(policy)
    task = scan_db_discover_task.delay(request.dsn, request.max_tables, request.limit, policy)
    # No DSN in source, same convention as every other DB source metadata in this file.
    await jobs.record_job(task.id, "db_discover", policy, source={"max_tables": request.max_tables})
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


@app.post("/jobs/{job_id}/retry", response_model=RetryJobResponse, dependencies=[Depends(require_api_key)])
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
    await _resolve_policy(policy)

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


@app.get("/jobs", response_model=JobListResponse, dependencies=[Depends(require_api_key)])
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


@app.get("/jobs/{job_id}", response_model=JobStatusResponse, dependencies=[Depends(require_api_key)])
def get_job(job_id: str) -> JobStatusResponse:
    result = AsyncResult(job_id, app=celery_app)
    status = result.status.lower()

    payload = None
    if result.ready():
        payload = result.result if result.successful() else {"error": str(result.result)}

    return JobStatusResponse(job_id=job_id, status=status, result=payload)


@app.get("/scans", response_model=ScanHistoryListResponse, dependencies=[Depends(require_api_key)])
async def list_scan_history(limit: int = 50, scan_type: Optional[str] = None) -> ScanHistoryListResponse:
    limit = max(1, min(limit, 200))
    rows = await history.list_scans(limit=limit, scan_type=scan_type)
    return ScanHistoryListResponse(scans=[ScanHistorySummary(**row) for row in rows])


@app.get("/scans/stats", response_model=ScanHistoryStatsResponse, dependencies=[Depends(require_api_key)])
async def scan_history_stats() -> ScanHistoryStatsResponse:
    # Registered before /scans/{scan_id} deliberately - Starlette matches
    # routes in declaration order, and "stats" would otherwise be captured as
    # a (invalid-UUID, 400-rejected) scan_id by the parameterized route below.
    counts = await history.count_by_classification()
    match_counts = await history.count_matches_by_classification()
    total = sum(counts.values())
    return ScanHistoryStatsResponse(total=total, match_totals=TierCounts(**match_counts), **counts)


@app.get("/data-map", response_model=DataMapResponse, dependencies=[Depends(require_api_key)])
async def data_map(limit: int = 200) -> DataMapResponse:
    # No route-ordering concern here (unlike /scans/stats vs /scans/{scan_id}) -
    # `/data-map` shares no path prefix with any parameterized route. Placed
    # next to /scans/stats anyway since both are scan_history aggregates.
    limit = max(1, min(limit, 500))
    rows = await history.data_map(limit=limit)
    return DataMapResponse(sources=[DataMapEntry(**row) for row in rows])


@app.get("/scans/{scan_id}", response_model=ScanHistoryDetail, dependencies=[Depends(require_api_key)])
async def get_scan_history(scan_id: str) -> ScanHistoryDetail:
    try:
        uuid.UUID(scan_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid scan id: {scan_id!r}")

    row = await history.get_scan(scan_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"No scan found with id {scan_id!r}")
    return ScanHistoryDetail(**row)


@app.delete("/scans/{scan_id}", dependencies=[Depends(require_api_key)])
async def delete_scan_history(scan_id: str) -> dict:
    try:
        uuid.UUID(scan_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid scan id: {scan_id!r}")

    deleted = await history.delete_scan(scan_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No scan found with id {scan_id!r}")
    return {"deleted": True, "id": scan_id}


@app.post("/false-positives", response_model=FalsePositiveResponse, dependencies=[Depends(require_api_key)])
async def create_false_positive(
    request: FalsePositiveCreateRequest,
    principal: Optional[dict] = Depends(get_optional_principal),
) -> FalsePositiveResponse:
    try:
        uuid.UUID(request.scan_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid scan id: {request.scan_id!r}")

    scan = await history.get_scan(request.scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail=f"No scan found with id {request.scan_id!r}")

    matches = scan["matches"]
    if request.match_index >= len(matches):
        raise HTTPException(
            status_code=400,
            detail=f"Scan {request.scan_id!r} has no match at index {request.match_index}",
        )
    match = matches[request.match_index]

    # Same derivation as POST /scan's triggered_by - email for a Keycloak
    # login, the integration's name for an integration key, "api-key" for the
    # shared key (or no bearer/integration credential at all).
    if principal and principal.get("email"):
        flagged_by = principal["email"]
    elif principal and principal.get("integration"):
        flagged_by = principal["integration"]
    else:
        flagged_by = "api-key"

    row = await false_positives.create_false_positive(
        scan_id=request.scan_id,
        match_index=request.match_index,
        detector_type=match["type"],
        confidence=match["confidence"],
        flagged_by=flagged_by,
    )
    return FalsePositiveResponse(**row)


@app.get("/false-positives", response_model=FalsePositiveListResponse, dependencies=[Depends(require_api_key)])
async def list_false_positives(limit: int = 50) -> FalsePositiveListResponse:
    limit = max(1, min(limit, 200))
    rows = await false_positives.list_false_positives(limit=limit)
    return FalsePositiveListResponse(false_positives=[FalsePositiveResponse(**row) for row in rows])


# Admin-only, unlike GET /false-positives - who-did-what across patterns,
# policies, integrations, and backups is itself admin-level information, not
# something every authenticated caller should be able to browse.
@app.get("/audit-log", response_model=AuditLogListResponse, dependencies=[Depends(require_role("admin"))])
async def list_audit_log(limit: int = 50) -> AuditLogListResponse:
    limit = max(1, min(limit, 200))
    rows = await audit.list_actions(limit=limit)
    return AuditLogListResponse(entries=[AuditLogEntryResponse(**row) for row in rows])


@app.post("/patterns", response_model=CustomPatternResponse, dependencies=[Depends(require_api_key)])
async def create_custom_pattern(
    request: CustomPatternRequest, principal: Optional[dict] = Depends(get_optional_principal)
) -> CustomPatternResponse:
    try:
        row = await custom_patterns.create_pattern(request.name, request.pattern, request.tier)
    except InvalidCustomPattern as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await audit.record_action(
        "pattern.create", "pattern", _actor_from_principal(principal), resource_id=row["id"], details={"name": row["name"]}
    )
    return CustomPatternResponse(**row)


@app.get("/patterns", response_model=CustomPatternListResponse, dependencies=[Depends(require_api_key)])
async def list_custom_patterns() -> CustomPatternListResponse:
    rows = await custom_patterns.list_patterns()
    return CustomPatternListResponse(patterns=[CustomPatternResponse(**row) for row in rows])


@app.patch("/patterns/{pattern_id}", response_model=CustomPatternResponse, dependencies=[Depends(require_api_key)])
async def update_custom_pattern(
    pattern_id: str,
    request: CustomPatternUpdateRequest,
    principal: Optional[dict] = Depends(get_optional_principal),
) -> CustomPatternResponse:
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
    await audit.record_action(
        "pattern.update", "pattern", _actor_from_principal(principal), resource_id=pattern_id, details={"name": row["name"]}
    )
    return CustomPatternResponse(**row)


@app.delete("/patterns/{pattern_id}", dependencies=[Depends(require_api_key)])
async def delete_custom_pattern(
    pattern_id: str, principal: Optional[dict] = Depends(get_optional_principal)
) -> dict:
    try:
        uuid.UUID(pattern_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid pattern id: {pattern_id!r}")

    deleted = await custom_patterns.delete_pattern(pattern_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No pattern found with id {pattern_id!r}")
    await audit.record_action("pattern.delete", "pattern", _actor_from_principal(principal), resource_id=pattern_id)
    return {"deleted": True, "id": pattern_id}


@app.post("/schedules", response_model=ScheduleResponse, dependencies=[Depends(require_api_key)])
async def create_schedule(request: ScheduleCreateRequest) -> ScheduleResponse:
    if request.scan_type not in ("db", "db_discover", "s3", "s3_prefix", "folder"):
        raise HTTPException(
            status_code=400,
            detail=(
                "scan_type must be 'db', 'db_discover', 's3', 's3_prefix', or 'folder' here - use "
                "POST /schedules/file for file schedules"
            ),
        )

    if request.scan_type == "db":
        try:
            db_connector.validate_identifier(request.table or "")
            for column in request.columns or []:
                db_connector.validate_identifier(column)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        config = {"table": request.table, "columns": request.columns, "limit": request.limit or 1000}
    elif request.scan_type == "db_discover":
        # No table/column identifiers to validate - see POST /scan/db/discover/async's own reasoning.
        config = {"max_tables": request.max_tables or 100, "limit": request.limit or 1000}
    elif request.scan_type == "s3":
        config = {"bucket": request.bucket, "key": request.key}
    elif request.scan_type == "s3_prefix":
        config = {
            "bucket": request.bucket,
            "prefix": request.prefix or "",
            "max_objects": request.max_objects or 500,
        }
    else:  # folder
        if not LOCAL_SCAN_ROOT:
            raise HTTPException(
                status_code=400,
                detail="Local folder scanning is disabled - the server has no LOCAL_SCAN_ROOT configured.",
            )
        config = {"path": request.path or "", "max_files": request.max_files or 500}

    try:
        row = await schedules.create_schedule(
            request.scan_type, request.policy, request.interval_minutes, config, dsn=request.dsn
        )
    except InvalidSchedule as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ScheduleResponse(**row)


@app.post("/schedules/file", response_model=ScheduleResponse, dependencies=[Depends(require_api_key)])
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


@app.get("/schedules", response_model=ScheduleListResponse, dependencies=[Depends(require_api_key)])
async def list_schedules() -> ScheduleListResponse:
    rows = await schedules.list_schedules()
    return ScheduleListResponse(schedules=[ScheduleResponse(**row) for row in rows])


@app.get("/schedules/{schedule_id}", response_model=ScheduleResponse, dependencies=[Depends(require_api_key)])
async def get_schedule(schedule_id: str) -> ScheduleResponse:
    try:
        uuid.UUID(schedule_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid schedule id: {schedule_id!r}")
    row = await schedules.get_schedule(schedule_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"No schedule found with id {schedule_id!r}")
    return ScheduleResponse(**row)


@app.patch("/schedules/{schedule_id}", response_model=ScheduleResponse, dependencies=[Depends(require_api_key)])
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


@app.delete("/schedules/{schedule_id}", dependencies=[Depends(require_api_key)])
async def delete_schedule(schedule_id: str) -> dict:
    try:
        uuid.UUID(schedule_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid schedule id: {schedule_id!r}")
    deleted = await schedules.delete_schedule(schedule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No schedule found with id {schedule_id!r}")
    return {"deleted": True, "id": schedule_id}


# Admin-only, like POST /scan - these are new endpoints (not part of the 24
# still deliberately left on require_api_key from the earlier Keycloak pass),
# so they go straight to require_role rather than needing a separate
# migration step. See api/integrations.py and claude_code_user_management_prompt.md.
@app.post("/integrations", response_model=IntegrationCreatedResponse)
async def create_integration(
    request: IntegrationCreateRequest, principal: Optional[dict] = Depends(require_role("admin"))
) -> IntegrationCreatedResponse:
    try:
        row = await integrations.create_integration(request.name)
    except InvalidIntegration as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await audit.record_action(
        "integration.create", "integration", _actor_from_principal(principal), resource_id=row["id"], details={"name": row["name"]}
    )
    return IntegrationCreatedResponse(**row)


@app.get("/integrations", response_model=IntegrationListResponse, dependencies=[Depends(require_role("admin"))])
async def list_integrations() -> IntegrationListResponse:
    rows = await integrations.list_integrations()
    return IntegrationListResponse(integrations=[IntegrationResponse(**row) for row in rows])


@app.delete("/integrations/{integration_id}")
async def revoke_integration(
    integration_id: str, principal: Optional[dict] = Depends(require_role("admin"))
) -> dict:
    try:
        uuid.UUID(integration_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid integration id: {integration_id!r}")
    revoked = await integrations.revoke_integration(integration_id)
    if not revoked:
        raise HTTPException(status_code=404, detail=f"No active integration found with id {integration_id!r}")
    await audit.record_action(
        "integration.revoke", "integration", _actor_from_principal(principal), resource_id=integration_id
    )
    return {"revoked": True, "id": integration_id}


# Writes are admin-only (authoring what "restricted" means for the whole
# deployment is an admin-level decision, same as integrations above); GET is
# on require_api_key like GET /patterns - a scan-time policy dropdown needs
# to list custom policies for any caller, not just admins.
@app.post("/policies", response_model=CustomPolicyResponse)
async def create_custom_policy(
    request: CustomPolicyCreateRequest, principal: Optional[dict] = Depends(require_role("admin"))
) -> CustomPolicyResponse:
    try:
        row = await custom_policies.create_policy(request.name, request.tiers)
    except InvalidCustomPolicy as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await audit.record_action(
        "policy.create", "policy", _actor_from_principal(principal), resource_id=row["id"], details={"name": row["name"]}
    )
    return CustomPolicyResponse(**row)


@app.get("/policies", response_model=CustomPolicyListResponse, dependencies=[Depends(require_api_key)])
async def list_custom_policies() -> CustomPolicyListResponse:
    rows = await custom_policies.list_policies()
    return CustomPolicyListResponse(policies=[CustomPolicyResponse(**row) for row in rows])


@app.get("/policies/detector-types", response_model=DetectorTypesResponse, dependencies=[Depends(require_api_key)])
async def list_detector_types() -> DetectorTypesResponse:
    return DetectorTypesResponse(detector_types=custom_policies.known_detector_types())


# Every shipped policies/*.yaml pack (Pakistani + international samples),
# with its description and full tier table - backs the dashboard's Standards
# page (dashboard/src/pages/StandardsPage.tsx), which shows what each pack
# is and how it classifies data without reading the YAML on GitHub. Not
# admin-only, unlike write access to custom policies - this is read-only
# reference information about how classification works, useful to any
# authenticated user.
@app.get("/policies/packs", response_model=PolicyPackListResponse, dependencies=[Depends(require_api_key)])
async def list_policy_packs() -> PolicyPackListResponse:
    return PolicyPackListResponse(packs=[PolicyPackInfoResponse(**pack) for pack in list_builtin_packs()])


@app.patch("/policies/{policy_id}", response_model=CustomPolicyResponse)
async def update_custom_policy(
    policy_id: str,
    request: CustomPolicyUpdateRequest,
    principal: Optional[dict] = Depends(require_role("admin")),
) -> CustomPolicyResponse:
    try:
        uuid.UUID(policy_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid policy id: {policy_id!r}")
    try:
        row = await custom_policies.update_policy(policy_id, name=request.name, tiers=request.tiers)
    except InvalidCustomPolicy as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if row is None:
        raise HTTPException(status_code=404, detail=f"No custom policy found with id {policy_id!r}")
    await audit.record_action(
        "policy.update", "policy", _actor_from_principal(principal), resource_id=policy_id, details={"name": row["name"]}
    )
    return CustomPolicyResponse(**row)


@app.delete("/policies/{policy_id}")
async def delete_custom_policy(
    policy_id: str, principal: Optional[dict] = Depends(require_role("admin"))
) -> dict:
    try:
        uuid.UUID(policy_id)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid policy id: {policy_id!r}")
    deleted = await custom_policies.delete_policy(policy_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No custom policy found with id {policy_id!r}")
    await audit.record_action("policy.delete", "policy", _actor_from_principal(principal), resource_id=policy_id)
    return {"deleted": True, "id": policy_id}


# Admin-only, like /integrations and writes to /policies - a backup contains
# every scan ever recorded plus every custom pattern/policy a Viewer might
# not be trusted to bulk-export. Returned as a raw Response (not a
# response_model) since the payload shape genuinely varies by `scope`; the
# dashboard triggers a browser download from this rather than displaying it.
@app.get("/backup")
async def download_backup(scope: str = "all", principal: Optional[dict] = Depends(require_role("admin"))) -> Response:
    try:
        payload = await backup.export_backup(scope)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await audit.record_action("backup.download", "backup", _actor_from_principal(principal), details={"scope": scope})
    filename = f"argus-backup-{scope}-{datetime.now(timezone.utc).date().isoformat()}.json"
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# Restores only custom_patterns/custom_policies from a GET /backup JSON file -
# see api/backup.py's import_backup for why scans/schedules/integrations are
# deliberately left out. Admin-only, same as the download side - uploading a
# batch of new detectors/policies is exactly as sensitive as authoring them
# by hand one at a time through POST /patterns and POST /policies.
@app.post("/backup/restore", response_model=RestoreBackupResponse)
async def restore_backup(
    file: UploadFile = File(...), principal: Optional[dict] = Depends(require_role("admin"))
) -> RestoreBackupResponse:
    content = await file.read()
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail=f"Not a valid backup file: {exc}")
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Not a valid backup file: expected a JSON object")

    result = await backup.import_backup(data)
    await audit.record_action(
        "backup.restore",
        "backup",
        _actor_from_principal(principal),
        details={"patterns_created": result["patterns"]["created"], "policies_created": result["policies"]["created"]},
    )
    return RestoreBackupResponse(**result)


# Separate from GET /backup above - a real pg_dump is a fundamentally
# different artifact (gzip-compressed SQL, not JSON) meant for disaster
# recovery/migration, not browsing, so it gets its own endpoint rather than
# a fourth `scope` value on the JSON one.
@app.get("/backup/database")
async def download_database_backup(principal: Optional[dict] = Depends(require_role("admin"))) -> Response:
    try:
        dump = await backup.export_database_dump()
    except backup.DatabaseBackupError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    await audit.record_action("backup.download_database", "backup", _actor_from_principal(principal))
    filename = f"argus-db-backup-{datetime.now(timezone.utc).date().isoformat()}.sql.gz"
    return Response(
        content=dump,
        media_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
