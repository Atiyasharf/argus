from typing import List

from fastapi import FastAPI
from pydantic import BaseModel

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
