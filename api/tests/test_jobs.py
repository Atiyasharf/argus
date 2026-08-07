import asyncio
import os
import uuid

import asyncpg
import pytest

from api import jobs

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


async def _seed_job_with_age(job_id: str, days_old: int) -> None:
    """Inserts directly via raw SQL (bypassing record_job) so submitted_at can be
    backdated - record_job always uses now(), which can't test expiry directly."""
    pool = await jobs.get_pool()
    async with pool.acquire() as conn:
        await conn.execute(jobs._CREATE_TABLE_SQL)
        await conn.execute(
            """
            INSERT INTO jobs (id, scan_type, policy, source, submitted_at)
            VALUES ($1, 'file', 'default', '{}'::jsonb, now() - make_interval(days => $2))
            """,
            uuid.UUID(job_id),
            days_old,
        )


@requires_db
def test_record_and_list_job():
    job_id = str(uuid.uuid4())
    asyncio.run(jobs.record_job(job_id, "file", "default", source={"filename": "x.txt"}))

    rows = asyncio.run(jobs.list_jobs(limit=50))
    row = next(r for r in rows if r["id"] == job_id)
    assert row["scan_type"] == "file"
    assert row["policy"] == "default"
    assert row["source"] == {"filename": "x.txt"}


@requires_db
def test_get_job_returns_the_stored_submission():
    job_id = str(uuid.uuid4())
    asyncio.run(jobs.record_job(job_id, "s3", "banking", source={"bucket": "b", "key": "k"}))

    row = asyncio.run(jobs.get_job(job_id))
    assert row is not None
    assert row["scan_type"] == "s3"
    assert row["policy"] == "banking"
    assert row["source"] == {"bucket": "b", "key": "k"}


@requires_db
def test_get_job_returns_none_for_unknown_id():
    assert asyncio.run(jobs.get_job(str(uuid.uuid4()))) is None


@requires_db
def test_list_jobs_orders_newest_first():
    first_id = str(uuid.uuid4())
    second_id = str(uuid.uuid4())
    asyncio.run(jobs.record_job(first_id, "file", "default", source={}))
    asyncio.run(jobs.record_job(second_id, "file", "default", source={}))

    rows = asyncio.run(jobs.list_jobs(limit=1))
    assert len(rows) == 1
    assert rows[0]["id"] == second_id


def test_record_job_never_raises_on_connection_failure(monkeypatch):
    from api import db

    monkeypatch.setattr(db, "DATABASE_URL", "postgresql://nope:nope@localhost:1/nope")
    # Should log and return, not raise, even though this DSN can't possibly connect.
    asyncio.run(jobs.record_job(str(uuid.uuid4()), "file", "default", source={}))


@requires_db
def test_record_job_deletes_rows_past_the_retention_window(monkeypatch):
    monkeypatch.setattr(jobs, "SCAN_HISTORY_RETENTION_DAYS", 90)
    expired_id = str(uuid.uuid4())

    asyncio.run(_seed_job_with_age(expired_id, 91))
    # Any record_job call triggers the piggybacked cleanup as a side effect.
    asyncio.run(jobs.record_job(str(uuid.uuid4()), "file", "default", source={}))

    ids = {row["id"] for row in asyncio.run(jobs.list_jobs(limit=200))}
    assert expired_id not in ids


@requires_db
def test_record_job_preserves_rows_within_the_retention_window(monkeypatch):
    monkeypatch.setattr(jobs, "SCAN_HISTORY_RETENTION_DAYS", 90)
    recent_id = str(uuid.uuid4())

    asyncio.run(_seed_job_with_age(recent_id, 89))
    asyncio.run(jobs.record_job(str(uuid.uuid4()), "file", "default", source={}))

    ids = {row["id"] for row in asyncio.run(jobs.list_jobs(limit=200))}
    assert recent_id in ids
