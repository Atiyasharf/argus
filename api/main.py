from typing import List, Optional

import asyncpg
from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from engine.connectors import db as db_connector
from engine.connectors import file as file_connector
from engine.detectors import detect_all

app = FastAPI(title="Argus", description="Sensitive data classification engine")


class ScanRequest(BaseModel):
    text: str


class MatchResponse(BaseModel):
    type: str
    text: str
    start: int
    end: int
    confidence: str


class ScanResponse(BaseModel):
    matches: List[MatchResponse]


class FileScanResponse(BaseModel):
    filename: str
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
    matches: List[DbMatchResponse]


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/scan", response_model=ScanResponse)
def scan(request: ScanRequest) -> ScanResponse:
    matches = detect_all(request.text)
    return ScanResponse(
        matches=[
            MatchResponse(
                type=match.detector,
                text=match.text,
                start=match.start,
                end=match.end,
                confidence=match.confidence.value,
            )
            for match in matches
        ]
    )


@app.post("/scan/file", response_model=FileScanResponse)
async def scan_file(file: UploadFile = File(...)) -> FileScanResponse:
    content = await file.read()
    try:
        text = file_connector.extract_text(file.filename or "", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    matches = detect_all(text)
    return FileScanResponse(
        filename=file.filename or "",
        matches=[
            MatchResponse(
                type=match.detector,
                text=match.text,
                start=match.start,
                end=match.end,
                confidence=match.confidence.value,
            )
            for match in matches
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

    return DbScanResponse(
        table=request.table,
        columns=columns,
        rows_scanned=rows_scanned,
        matches=[
            DbMatchResponse(
                type=match.detector,
                text=match.text,
                start=match.start,
                end=match.end,
                confidence=match.confidence.value,
                column=match.metadata["column"],
                row=match.metadata["row"],
            )
            for match in matches
        ],
    )
