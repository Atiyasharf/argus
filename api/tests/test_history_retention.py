import asyncio
import os
import uuid

import asyncpg
import pytest

from api import history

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


async def _seed_row_with_age(scan_id: str, days_old: int) -> None:
    """Inserts directly via raw SQL (bypassing record_scan) so created_at can be
    backdated - record_scan always uses now(), which can't test expiry directly."""
    pool = await history.get_pool()
    async with pool.acquire() as conn:
        await conn.execute(history._CREATE_TABLE_SQL)
        await conn.execute(
            """
            INSERT INTO scan_history (id, scan_type, mode, policy, classification, match_count, source, matches, created_at)
            VALUES ($1, 'text', 'sync', 'default', 'public', 0, '{}'::jsonb, '[]'::jsonb, now() - make_interval(days => $2))
            """,
            uuid.UUID(scan_id),
            days_old,
        )


@requires_db
def test_record_scan_deletes_rows_past_the_retention_window(monkeypatch):
    monkeypatch.setattr(history, "SCAN_HISTORY_RETENTION_DAYS", 90)
    expired_id = str(uuid.uuid4())
    fresh_id = str(uuid.uuid4())

    asyncio.run(_seed_row_with_age(expired_id, 91))
    assert asyncio.run(history.get_scan(expired_id)) is not None  # seeded correctly

    # Any record_scan call triggers the piggybacked cleanup as a side effect.
    asyncio.run(history.record_scan(fresh_id, "text", "sync", "default", "public", [], source={}))

    assert asyncio.run(history.get_scan(expired_id)) is None
    assert asyncio.run(history.get_scan(fresh_id)) is not None


@requires_db
def test_record_scan_preserves_rows_within_the_retention_window(monkeypatch):
    monkeypatch.setattr(history, "SCAN_HISTORY_RETENTION_DAYS", 90)
    recent_id = str(uuid.uuid4())

    asyncio.run(_seed_row_with_age(recent_id, 89))
    asyncio.run(history.record_scan(str(uuid.uuid4()), "text", "sync", "default", "public", [], source={}))

    assert asyncio.run(history.get_scan(recent_id)) is not None


@requires_db
def test_retention_period_is_configurable(monkeypatch):
    monkeypatch.setattr(history, "SCAN_HISTORY_RETENTION_DAYS", 1)
    old_under_short_window = str(uuid.uuid4())
    still_fresh = str(uuid.uuid4())

    asyncio.run(_seed_row_with_age(old_under_short_window, 2))
    asyncio.run(_seed_row_with_age(still_fresh, 0))
    asyncio.run(history.record_scan(str(uuid.uuid4()), "text", "sync", "default", "public", [], source={}))

    assert asyncio.run(history.get_scan(old_under_short_window)) is None
    assert asyncio.run(history.get_scan(still_fresh)) is not None
