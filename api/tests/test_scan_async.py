import time

import pytest
import redis
from fastapi.testclient import TestClient

from api.config import REDIS_URL
from api.main import app
from api.tasks import celery_app

client = TestClient(app)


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


def test_scan_db_async_rejects_bad_identifier_before_enqueueing():
    # Identifier validation happens before .delay(), so this needs no Celery/Redis at all.
    response = client.post(
        "/scan/db/async",
        json={"dsn": "postgresql://x", "table": "customers; DROP TABLE users;--"},
    )
    assert response.status_code == 400
    assert "Invalid identifier" in response.json()["detail"]


def test_scan_file_async_rejects_oversized_file_before_enqueueing():
    big_content = b"x" * (10 * 1024 * 1024 + 1)
    response = client.post(
        "/scan/file/async",
        files={"file": ("big.txt", big_content, "text/plain")},
    )
    assert response.status_code == 400
    assert "exceeds" in response.json()["detail"]


@requires_redis
def test_job_status_for_unknown_id_is_pending():
    response = client.get("/jobs/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "pending"
    assert body["result"] is None


@requires_worker
def test_scan_file_async_round_trip():
    response = client.post(
        "/scan/file/async",
        files={"file": ("notes.txt", b"My CNIC is 42101-1234567-1.", "text/plain")},
    )
    assert response.status_code == 200
    job_id = response.json()["job_id"]

    body = _poll_job(job_id)
    assert body["status"] == "success"
    cnic_matches = [m for m in body["result"]["matches"] if m["type"] == "CNIC"]
    assert len(cnic_matches) == 1
    assert body["result"]["classification"] == "restricted"


@requires_worker
def test_scan_s3_async_round_trip_missing_object():
    response = client.post("/scan/s3/async", json={"bucket": "argus-test", "key": "does-not-exist.txt"})
    assert response.status_code == 200
    job_id = response.json()["job_id"]

    body = _poll_job(job_id)
    # The task caught the connector's error and returned it rather than raising,
    # so the job itself still reports "success" - the failure is inside the result.
    assert body["status"] == "success"
    assert "error" in body["result"]


def test_scan_s3_prefix_async_returns_job_id():
    # No S3 target configured for this environment/worker - just confirms the
    # submit endpoint enqueues and returns a job id. Full round-trip behavior
    # (skip-on-error, prefix filtering, truncation) is covered live in
    # engine/tests/test_s3_connector.py's Stubber tests and was manually
    # verified against a real worker + S3-compatible server before this change
    # was committed.
    response = client.post("/scan/s3/prefix/async", json={"bucket": "argus-test", "prefix": "customers/"})
    assert response.status_code == 200
    assert "job_id" in response.json()
