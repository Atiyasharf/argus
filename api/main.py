import base64
from typing import List, Optional, Sequence, Tuple

import asyncpg
from celery.result import AsyncResult
from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from api.config import S3_ENDPOINT_URL, S3_REGION_NAME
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
    policy: str
    classification: str
    matches: List[MatchResponse]


class FileScanResponse(BaseModel):
    filename: str
    policy: str
    classification: str
    matches: List[MatchResponse]


class S3ScanRequest(BaseModel):
    bucket: str
    key: str


class S3ScanResponse(BaseModel):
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


def _classify(matches: Sequence[Match], policy: str = "default") -> Tuple[List[Tier], Tier]:
    tiers = classify_matches(matches, policy=policy)
    return tiers, overall_tier(tiers)


def _validate_policy(policy: str) -> None:
    """Fail fast on an unknown policy pack name, before doing any scan work."""
    try:
        load_policy_pack(policy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/scan", response_model=ScanResponse)
def scan(request: ScanRequest, policy: str = "default") -> ScanResponse:
    _validate_policy(policy)
    matches = detect_all(request.text)
    tiers, overall = _classify(matches, policy)
    return ScanResponse(
        policy=policy,
        classification=overall.value,
        matches=[
            MatchResponse(
                type=match.detector,
                text=match.text,
                start=match.start,
                end=match.end,
                confidence=match.confidence.value,
                sensitivity=tier.value,
            )
            for match, tier in zip(matches, tiers)
        ],
    )


@app.post("/scan/file", response_model=FileScanResponse)
async def scan_file(file: UploadFile = File(...), policy: str = "default") -> FileScanResponse:
    _validate_policy(policy)
    content = await file.read()
    try:
        text = file_connector.extract_text(file.filename or "", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    matches = detect_all(text)
    tiers, overall = _classify(matches, policy)
    return FileScanResponse(
        filename=file.filename or "",
        policy=policy,
        classification=overall.value,
        matches=[
            MatchResponse(
                type=match.detector,
                text=match.text,
                start=match.start,
                end=match.end,
                confidence=match.confidence.value,
                sensitivity=tier.value,
            )
            for match, tier in zip(matches, tiers)
        ],
    )


@app.post("/scan/file/async", response_model=JobResponse)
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
    return JobResponse(job_id=task.id)


@app.post("/scan/s3", response_model=S3ScanResponse)
def scan_s3(request: S3ScanRequest, policy: str = "default") -> S3ScanResponse:
    # Deliberately a sync `def`, not `async def`: boto3 is a blocking client, and FastAPI
    # runs sync path operations in a threadpool automatically, so this can't stall the
    # event loop the way an `await`-free blocking call inside `async def` would.
    _validate_policy(policy)
    try:
        text = s3_connector.fetch_object_text(
            request.bucket, request.key, endpoint_url=S3_ENDPOINT_URL, region_name=S3_REGION_NAME
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    matches = detect_all(text)
    tiers, overall = _classify(matches, policy)
    return S3ScanResponse(
        bucket=request.bucket,
        key=request.key,
        policy=policy,
        classification=overall.value,
        matches=[
            MatchResponse(
                type=match.detector,
                text=match.text,
                start=match.start,
                end=match.end,
                confidence=match.confidence.value,
                sensitivity=tier.value,
            )
            for match, tier in zip(matches, tiers)
        ],
    )


@app.post("/scan/s3/async", response_model=JobResponse)
def scan_s3_async(request: S3ScanRequest, policy: str = "default") -> JobResponse:
    _validate_policy(policy)
    task = scan_s3_task.delay(request.bucket, request.key, policy)
    return JobResponse(job_id=task.id)


@app.post("/scan/s3/prefix/async", response_model=JobResponse)
def scan_s3_prefix_async(request: S3PrefixScanRequest, policy: str = "default") -> JobResponse:
    # Async only: scanning a whole prefix is exactly the kind of work the queue
    # exists for, and /scan/s3 stays simple for the single-object case.
    _validate_policy(policy)
    task = scan_s3_prefix_task.delay(request.bucket, request.prefix, request.max_objects, policy)
    return JobResponse(job_id=task.id)


@app.post("/scan/db", response_model=DbScanResponse)
async def scan_db(request: DbScanRequest, policy: str = "default") -> DbScanResponse:
    try:
        db_connector.validate_identifier(request.table)
        for column in request.columns or []:
            db_connector.validate_identifier(column)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _validate_policy(policy)

    try:
        conn = await asyncpg.connect(request.dsn)
    except Exception:
        # Deliberately generic: asyncpg exceptions can echo connection details, and the
        # DSN carries credentials, so we don't forward driver internals to the caller.
        raise HTTPException(status_code=400, detail="Could not connect to the database with the given DSN.")

    try:
        matches, rows_scanned, columns = await db_connector.scan_table(
            conn, request.table, request.columns, request.limit
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Scan failed: {exc}") from exc
    finally:
        await conn.close()

    tiers, overall = _classify(matches, policy)
    return DbScanResponse(
        table=request.table,
        columns=columns,
        rows_scanned=rows_scanned,
        policy=policy,
        classification=overall.value,
        matches=[
            DbMatchResponse(
                type=match.detector,
                text=match.text,
                start=match.start,
                end=match.end,
                confidence=match.confidence.value,
                sensitivity=tier.value,
                column=match.metadata["column"],
                row=match.metadata["row"],
            )
            for match, tier in zip(matches, tiers)
        ],
    )


@app.post("/scan/db/async", response_model=JobResponse)
async def scan_db_async(request: DbScanRequest, policy: str = "default") -> JobResponse:
    try:
        db_connector.validate_identifier(request.table)
        for column in request.columns or []:
            db_connector.validate_identifier(column)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _validate_policy(policy)

    task = scan_db_task.delay(request.dsn, request.table, request.columns, request.limit, policy)
    return JobResponse(job_id=task.id)


@app.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_job(job_id: str) -> JobStatusResponse:
    result = AsyncResult(job_id, app=celery_app)
    status = result.status.lower()

    payload = None
    if result.ready():
        payload = result.result if result.successful() else {"error": str(result.result)}

    return JobStatusResponse(job_id=job_id, status=status, result=payload)
