import os
from typing import List, Optional, Sequence, Tuple

import asyncpg
from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from engine.connectors import db as db_connector
from engine.connectors import file as file_connector
from engine.connectors import s3 as s3_connector
from engine.detectors import detect_all
from engine.detectors.base import Match
from engine.policy import Tier, classify_matches, overall_tier

app = FastAPI(title="Argus", description="Sensitive data classification engine")

# S3 connection settings are server-side config, not caller-supplied - credentials
# come from boto3's own chain (env vars, ~/.aws/credentials, or an instance role).
S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL")
S3_REGION_NAME = os.environ.get("S3_REGION_NAME")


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
    classification: str
    matches: List[MatchResponse]


class FileScanResponse(BaseModel):
    filename: str
    classification: str
    matches: List[MatchResponse]


class S3ScanRequest(BaseModel):
    bucket: str
    key: str


class S3ScanResponse(BaseModel):
    bucket: str
    key: str
    classification: str
    matches: List[MatchResponse]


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
    classification: str
    matches: List[DbMatchResponse]


def _classify(matches: Sequence[Match]) -> Tuple[List[Tier], Tier]:
    tiers = classify_matches(matches)
    return tiers, overall_tier(tiers)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/scan", response_model=ScanResponse)
def scan(request: ScanRequest) -> ScanResponse:
    matches = detect_all(request.text)
    tiers, overall = _classify(matches)
    return ScanResponse(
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
async def scan_file(file: UploadFile = File(...)) -> FileScanResponse:
    content = await file.read()
    try:
        text = file_connector.extract_text(file.filename or "", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    matches = detect_all(text)
    tiers, overall = _classify(matches)
    return FileScanResponse(
        filename=file.filename or "",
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


@app.post("/scan/s3", response_model=S3ScanResponse)
def scan_s3(request: S3ScanRequest) -> S3ScanResponse:
    # Deliberately a sync `def`, not `async def`: boto3 is a blocking client, and FastAPI
    # runs sync path operations in a threadpool automatically, so this can't stall the
    # event loop the way an `await`-free blocking call inside `async def` would.
    try:
        text = s3_connector.fetch_object_text(
            request.bucket, request.key, endpoint_url=S3_ENDPOINT_URL, region_name=S3_REGION_NAME
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    matches = detect_all(text)
    tiers, overall = _classify(matches)
    return S3ScanResponse(
        bucket=request.bucket,
        key=request.key,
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


@app.post("/scan/db", response_model=DbScanResponse)
async def scan_db(request: DbScanRequest) -> DbScanResponse:
    try:
        db_connector.validate_identifier(request.table)
        for column in request.columns or []:
            db_connector.validate_identifier(column)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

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

    tiers, overall = _classify(matches)
    return DbScanResponse(
        table=request.table,
        columns=columns,
        rows_scanned=rows_scanned,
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
