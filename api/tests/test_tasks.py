import asyncio
import base64
import os
import uuid

import asyncpg
import pytest

from api.tasks import scan_db_task, scan_file_task, scan_s3_prefix_task, scan_s3_task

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


requires_db = pytest.mark.skipif(
    not _db_available(),
    reason=f"Postgres not reachable at {TEST_DSN}; start deploy/docker-compose.dev.yml",
)


async def _run_sql(*statements: str, params: list = None) -> None:
    conn = await asyncpg.connect(TEST_DSN)
    try:
        for i, statement in enumerate(statements):
            args = params[i] if params and i < len(params) else []
            await conn.execute(statement, *args)
    finally:
        await conn.close()


# `.apply(args=...)` runs the task synchronously with no broker/backend involved
# (like a direct call), but - unlike calling the task instance directly - it builds
# a real request context, so `self.request.id` is a genuine UUID instead of None.
# That id becomes the scan's history record id, so it matters here.


def test_scan_file_task_detects_cnic():
    content_b64 = base64.b64encode(b"My CNIC is 42101-1234567-1.").decode("ascii")
    result = scan_file_task.apply(args=("notes.txt", content_b64)).get()
    assert uuid.UUID(result["scan_id"])
    assert result["filename"] == "notes.txt"
    assert result["classification"] == "restricted"
    cnic_matches = [m for m in result["matches"] if m["type"] == "CNIC"]
    assert len(cnic_matches) == 1


def test_scan_file_task_returns_error_for_unsupported_type():
    # .doc (legacy pre-2007 Word) is deliberately not supported - see the
    # SUPPORTED_EXTENSIONS comment in engine/connectors/file.py for why.
    content_b64 = base64.b64encode(b"legacy word doc bytes").decode("ascii")
    result = scan_file_task.apply(args=("report.doc", content_b64)).get()
    assert "error" in result
    assert "Unsupported file type" in result["error"]


def test_scan_s3_task_returns_error_for_missing_credentials_or_object():
    # No real S3 target configured for this unit test - just confirms the task
    # catches the connector's ValueError and returns it rather than raising.
    result = scan_s3_task.apply(args=("nonexistent-bucket-argus-unit-test", "notes.txt")).get()
    assert "error" in result


def test_scan_s3_prefix_task_returns_error_for_missing_bucket():
    result = scan_s3_prefix_task.apply(args=("nonexistent-bucket-argus-unit-test", "", 500)).get()
    assert "error" in result


@requires_db
def test_scan_db_task_detects_cnic_in_table():
    asyncio.run(
        _run_sql(
            "DROP TABLE IF EXISTS argus_test_task_customers",
            "CREATE TABLE argus_test_task_customers (id serial primary key, notes text)",
            "INSERT INTO argus_test_task_customers (notes) VALUES ($1)",
            params=[[], [], ["Customer CNIC is 42101-1234567-1."]],
        )
    )
    try:
        result = scan_db_task.apply(args=(TEST_DSN, "argus_test_task_customers", ["notes"], 1000)).get()
        assert uuid.UUID(result["scan_id"])
        assert result["rows_scanned"] == 1
        cnic_matches = [m for m in result["matches"] if m["type"] == "CNIC"]
        assert len(cnic_matches) == 1
        assert result["classification"] == "restricted"
    finally:
        asyncio.run(_run_sql("DROP TABLE IF EXISTS argus_test_task_customers"))


def test_scan_db_task_returns_error_for_bad_dsn():
    result = scan_db_task.apply(args=("postgresql://nope:nope@localhost:1/nope", "customers", None, 1000)).get()
    assert "error" in result
