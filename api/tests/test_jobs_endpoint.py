import asyncio
import os

import asyncpg
import pytest
import redis
from fastapi.testclient import TestClient

from api.config import REDIS_URL
from api.main import app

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


requires_db = pytest.mark.skipif(
    not _db_available(),
    reason=f"Postgres not reachable at {TEST_DSN}; start deploy/docker-compose.dev.yml",
)
requires_redis = pytest.mark.skipif(not _redis_available(), reason=f"Redis not reachable at {REDIS_URL}")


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
