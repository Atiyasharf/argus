import asyncio
import os
import time
import uuid

import asyncpg
import pytest
import redis
from fastapi.testclient import TestClient

from api.config import REDIS_URL
from api.main import app
from api.tasks import celery_app

client = TestClient(app)

TEST_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://argus:argus@localhost:5432/argus")


def _db_available() -> bool:
    async def _check() -> bool:
        try:
            conn = await asyncpg.connect(TEST_DSN, timeout=2)
        except Exception:
            return False
        await conn.close()
        return True

    return asyncio.run(_check())


def _redis_available() -> bool:
    try:
        return redis.Redis.from_url(REDIS_URL, socket_connect_timeout=2).ping()
    except Exception:
        return False


def _worker_available() -> bool:
    try:
        pong = celery_app.control.inspect(timeout=2).ping()
    except Exception:
        return False
    return bool(pong)


requires_db = pytest.mark.skipif(
    not _db_available(),
    reason=f"Postgres not reachable at {TEST_DSN}; start deploy/docker-compose.dev.yml",
)
requires_redis = pytest.mark.skipif(not _redis_available(), reason=f"Redis not reachable at {REDIS_URL}")
requires_worker = pytest.mark.skipif(
    not _worker_available(),
    reason="No Celery worker responding; start deploy/docker-compose.dev.yml (includes the worker service)",
)


def _poll_job(job_id: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/jobs/{job_id}")
        assert response.status_code == 200
        body = response.json()
        if body["status"] in ("success", "failure"):
            return body
        time.sleep(0.3)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout}s")


@requires_db
@requires_redis
def test_async_file_submission_appears_in_job_list():
    response = client.post(
        "/scan/file/async",
        files={"file": ("marker.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 200
    job_id = response.json()["job_id"]

    listing = client.get("/jobs?limit=50")
    assert listing.status_code == 200
    rows = {row["job_id"]: row for row in listing.json()["jobs"]}
    assert job_id in rows
    row = rows[job_id]
    assert row["scan_type"] == "file"
    assert row["policy"] == "default"
    assert row["source"] == {"filename": "marker.txt"}
    assert row["status"] in ("pending", "started", "success", "failure")


@requires_db
@requires_redis
def test_async_db_submission_never_records_dsn_in_job_source():
    response = client.post(
        "/scan/db/async",
        json={"dsn": "postgresql://secret:pw@host/db", "table": "customers"},
    )
    assert response.status_code == 200
    job_id = response.json()["job_id"]

    listing = client.get("/jobs?limit=50")
    row = next(r for r in listing.json()["jobs"] if r["job_id"] == job_id)
    assert "dsn" not in row["source"]
    assert "secret" not in str(row["source"])


def test_retry_rejects_malformed_job_id():
    response = client.post("/jobs/not-a-uuid/retry")
    assert response.status_code == 400


@requires_db
def test_retry_404s_for_unknown_job_id():
    response = client.post(f"/jobs/{uuid.uuid4()}/retry")
    assert response.status_code == 404


@requires_db
@requires_worker
def test_retry_failed_s3_job_creates_a_new_job():
    response = client.post("/scan/s3/async", json={"bucket": "argus-test", "key": "does-not-exist.txt"})
    job_id = response.json()["job_id"]
    body = _poll_job(job_id)
    assert body["status"] == "success"
    assert "error" in body["result"]  # the task ran fine but the scan itself failed

    retry = client.post(f"/jobs/{job_id}/retry")
    assert retry.status_code == 200
    retry_body = retry.json()
    assert retry_body["retried_from"] == job_id
    new_job_id = retry_body["job_id"]
    assert new_job_id != job_id

    # The new job is a real, independently-tracked submission with the same source,
    # and GET /jobs shows the lineage back to the job it retried.
    listing = client.get("/jobs?limit=50")
    row = next(r for r in listing.json()["jobs"] if r["job_id"] == new_job_id)
    assert row["scan_type"] == "s3"
    assert row["source"] == {"bucket": "argus-test", "key": "does-not-exist.txt"}
    assert row["retried_from"] == job_id
    original_row = next(r for r in listing.json()["jobs"] if r["job_id"] == job_id)
    assert original_row["retried_from"] is None
    new_body = _poll_job(new_job_id)
    assert "error" in new_body["result"]


@requires_db
@requires_worker
def test_retry_failed_file_job_is_rejected():
    # .doc (legacy pre-2007 Word) is deliberately not supported - see the
    # SUPPORTED_EXTENSIONS comment in engine/connectors/file.py for why.
    # The specific failure reason doesn't matter to this test - only that
    # scan_type == "file" is never retryable, regardless of why it failed.
    response = client.post(
        "/scan/file/async",
        files={"file": ("report.doc", b"legacy word doc bytes", "application/msword")},
    )
    job_id = response.json()["job_id"]
    body = _poll_job(job_id)
    assert "error" in body["result"]  # unsupported file type

    retry = client.post(f"/jobs/{job_id}/retry")
    assert retry.status_code == 400
    assert "never persisted" in retry.json()["detail"]


@requires_db
@requires_worker
def test_retry_failed_db_job_is_rejected():
    response = client.post(
        "/scan/db/async",
        json={"dsn": "postgresql://nope:nope@localhost:1/nope", "table": "customers"},
    )
    job_id = response.json()["job_id"]
    body = _poll_job(job_id)
    assert "error" in body["result"]  # bad DSN

    retry = client.post(f"/jobs/{job_id}/retry")
    assert retry.status_code == 400
    assert "never persisted" in retry.json()["detail"]


@requires_db
@requires_worker
def test_retry_rejects_a_job_that_has_not_failed():
    # A file scan that succeeds cleanly - not retryable anyway, but the "hasn't
    # failed" check runs before the scan-type check, so this exercises that path.
    response = client.post(
        "/scan/file/async",
        files={"file": ("notes.txt", b"Nothing sensitive here.", "text/plain")},
    )
    job_id = response.json()["job_id"]
    body = _poll_job(job_id)
    assert "error" not in body["result"]

    retry = client.post(f"/jobs/{job_id}/retry")
    assert retry.status_code == 400
    assert "nothing to retry" in retry.json()["detail"]
