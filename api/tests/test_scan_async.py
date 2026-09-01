import asyncio
import os
import time

import asyncpg
import pytest
import redis
from fastapi.testclient import TestClient

from api import history
from api.config import REDIS_URL
from api.main import app
from api.tasks import celery_app
from api.tests.test_scan_db import TEST_DSN, requires_db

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


def test_scan_folder_async_400s_when_local_scan_root_unset():
    # Default state (no LOCAL_SCAN_ROOT configured) - the safe default, see
    # api/config.py. Checked before enqueueing, so this is a clean 400 with
    # no job ever submitted.
    response = client.post("/scan/folder/async", json={"path": ""})
    assert response.status_code == 400
    assert "LOCAL_SCAN_ROOT" in response.json()["detail"]


def test_scan_folder_async_enqueues_when_local_scan_root_is_set(monkeypatch, tmp_path):
    import api.main as main_module

    monkeypatch.setattr(main_module, "LOCAL_SCAN_ROOT", str(tmp_path))
    response = client.post("/scan/folder/async", json={"path": ""})
    assert response.status_code == 200
    assert "job_id" in response.json()


@requires_db
def test_scan_folder_task_full_round_trip(monkeypatch, tmp_path):
    # .apply() runs the task body synchronously in this process (no
    # broker/worker needed) - this is what actually exercises
    # folder_connector.scan_folder + history.record_scan end to end, unlike
    # the two tests above which only check the submit endpoint's own request
    # handling.
    import api.tasks as tasks_module

    (tmp_path / "customers.txt").write_bytes(b"Customer CNIC is 42101-1234567-1.")
    monkeypatch.setattr(tasks_module, "LOCAL_SCAN_ROOT", str(tmp_path))

    result = tasks_module.scan_folder_task.apply(args=("", 500, "default")).get()
    assert "error" not in result
    assert result["scanned_paths"] == ["customers.txt"]
    assert result["classification"] == "restricted"
    cnic_matches = [m for m in result["matches"] if m["type"] == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0]["path"] == "customers.txt"

    asyncio.run(history.delete_scan(result["scan_id"]))


def test_scan_folder_upload_async_rejects_empty_upload():
    response = client.post("/scan/folder-upload/async", files=[])
    assert response.status_code == 422  # FastAPI's own "files" is required, before our own empty-list check


def test_scan_folder_upload_async_enqueues_no_local_scan_root_needed():
    # Unlike /scan/folder/async, this one needs no LOCAL_SCAN_ROOT at all - the
    # default (unset) state is exactly what's under test here.
    response = client.post(
        "/scan/folder-upload/async",
        files=[
            ("files", ("customers/a.txt", b"hello", "text/plain")),
            ("files", ("customers/b.txt", b"world", "text/plain")),
        ],
    )
    assert response.status_code == 200
    assert "job_id" in response.json()


@requires_db
def test_scan_folder_upload_task_full_round_trip():
    # Same .apply()-in-process reasoning as test_scan_folder_task_full_round_trip
    # above - exercises folder_connector.scan_uploaded_files + history.record_scan
    # end to end with no broker/worker needed.
    import base64

    import api.tasks as tasks_module

    files_b64 = [
        ["customers/a.txt", base64.b64encode(b"Customer CNIC is 42101-1234567-1.").decode("ascii")],
        ["customers/b.txt", base64.b64encode(b"Nothing sensitive here.").decode("ascii")],
    ]
    result = tasks_module.scan_folder_upload_task.apply(args=(files_b64, 500, "default")).get()
    assert "error" not in result
    assert set(result["scanned_paths"]) == {"customers/a.txt", "customers/b.txt"}
    assert result["classification"] == "restricted"
    cnic_matches = [m for m in result["matches"] if m["type"] == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0]["path"] == "customers/a.txt"

    asyncio.run(history.delete_scan(result["scan_id"]))


def test_scan_archive_async_rejects_unsupported_extension_before_enqueueing():
    response = client.post(
        "/scan/archive/async",
        files={"file": ("notes.rar", b"whatever", "application/octet-stream")},
    )
    assert response.status_code == 400
    assert "Unsupported archive type" in response.json()["detail"]


def test_scan_archive_async_enqueues_a_real_zip():
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("notes.txt", "hello")
    response = client.post(
        "/scan/archive/async",
        files={"file": ("bundle.zip", buf.getvalue(), "application/zip")},
    )
    assert response.status_code == 200
    assert "job_id" in response.json()


@requires_db
def test_scan_archive_task_full_round_trip():
    # Same .apply()-in-process reasoning as the folder/folder-upload
    # round-trip tests above - exercises archive_connector.scan_archive +
    # history.record_scan end to end with no broker/worker needed.
    import base64
    import io
    import zipfile

    import api.tasks as tasks_module

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("customers/a.txt", "Customer CNIC is 42101-1234567-1.")
        zf.writestr("customers/b.txt", "Nothing sensitive here.")
    content_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    result = tasks_module.scan_archive_task.apply(args=("bundle.zip", content_b64, 500, "default")).get()
    assert "error" not in result
    assert set(result["scanned_paths"]) == {"customers/a.txt", "customers/b.txt"}
    assert result["classification"] == "restricted"
    cnic_matches = [m for m in result["matches"] if m["type"] == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0]["path"] == "customers/a.txt"

    asyncio.run(history.delete_scan(result["scan_id"]))


@requires_worker
@requires_db
def test_scan_db_discover_async_round_trip():
    # Unlike every other test in this file, this one needs the actual
    # containerized `worker` service to open the DB connection itself (the
    # sync /scan/db endpoint runs in-process via TestClient on the host, but
    # an async task only executes once Celery's real worker picks it up from
    # Redis) - so the DSN handed to the API has to be reachable *from inside
    # that container*, where "localhost" means the worker container itself,
    # not this host. `postgres` is the docker-compose service's own internal
    # DNS name (see deploy/docker-compose.dev.yml's DATABASE_URL), reachable
    # from any container on the same compose network. Setup/teardown still
    # use TEST_DSN (host-reachable) since those run directly in this process.
    worker_dsn = os.environ.get("TEST_DATABASE_URL_FOR_WORKER", TEST_DSN.replace("localhost", "postgres"))

    async def _setup() -> None:
        conn = await asyncpg.connect(TEST_DSN)
        try:
            await conn.execute("DROP TABLE IF EXISTS argus_test_discover_a")
            await conn.execute("CREATE TABLE argus_test_discover_a (id serial primary key, notes text)")
            await conn.execute("INSERT INTO argus_test_discover_a (notes) VALUES ($1)", "Customer CNIC is 42101-1234567-1.")
        finally:
            await conn.close()

    async def _teardown() -> None:
        conn = await asyncpg.connect(TEST_DSN)
        try:
            await conn.execute("DROP TABLE IF EXISTS argus_test_discover_a")
        finally:
            await conn.close()

    asyncio.run(_setup())
    try:
        response = client.post("/scan/db/discover/async", json={"dsn": worker_dsn})
        assert response.status_code == 200
        job_id = response.json()["job_id"]

        body = _poll_job(job_id)
        assert body["status"] == "success"
        result = body["result"]
        assert "argus_test_discover_a" in result["scanned_tables"]
        cnic_matches = [
            m for m in result["matches"] if m["type"] == "CNIC" and m["table"] == "argus_test_discover_a"
        ]
        assert len(cnic_matches) == 1
        assert cnic_matches[0]["confidence"] == "high"
    finally:
        asyncio.run(_teardown())
