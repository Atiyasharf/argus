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


@requires_db
def test_record_and_get_scan_strips_matched_text():
    scan_id = str(uuid.uuid4())
    matches = [
        {"type": "CNIC", "text": "42101-1234567-1", "start": 0, "end": 16, "confidence": "high", "sensitivity": "restricted"}
    ]
    asyncio.run(
        history.record_scan(scan_id, "text", "sync", "default", "restricted", matches, source={"note": "test"})
    )

    row = asyncio.run(history.get_scan(scan_id))
    assert row is not None
    assert row["id"] == scan_id
    assert row["scan_type"] == "text"
    assert row["mode"] == "sync"
    assert row["classification"] == "restricted"
    assert row["match_count"] == 1
    assert row["source"] == {"note": "test"}
    assert len(row["matches"]) == 1
    assert row["matches"][0]["type"] == "CNIC"
    assert "text" not in row["matches"][0]  # the actual matched value must never be persisted


@requires_db
def test_get_scan_returns_none_for_unknown_id():
    assert asyncio.run(history.get_scan(str(uuid.uuid4()))) is None


@requires_db
def test_list_scans_filters_by_scan_type_and_orders_newest_first():
    marker = str(uuid.uuid4())[:8]
    text_id = str(uuid.uuid4())
    file_id = str(uuid.uuid4())
    asyncio.run(
        history.record_scan(text_id, "text", "sync", "default", "public", [], source={"marker": marker})
    )
    asyncio.run(
        history.record_scan(file_id, "file", "sync", "default", "public", [], source={"marker": marker, "filename": "x.txt"})
    )

    text_only = asyncio.run(history.list_scans(limit=50, scan_type="text"))
    text_ids = {row["id"] for row in text_only}
    assert text_id in text_ids
    assert file_id not in text_ids

    all_recent = asyncio.run(history.list_scans(limit=1))
    assert len(all_recent) == 1
    assert all_recent[0]["id"] == file_id  # most recently inserted


def test_record_scan_never_raises_on_connection_failure(monkeypatch):
    from api import db

    monkeypatch.setattr(db, "DATABASE_URL", "postgresql://nope:nope@localhost:1/nope")
    # Should log and return, not raise, even though this DSN can't possibly connect.
    asyncio.run(
        history.record_scan(str(uuid.uuid4()), "text", "sync", "default", "public", [], source={})
    )


@requires_db
def test_delete_scan_removes_the_row_and_returns_true():
    scan_id = str(uuid.uuid4())
    asyncio.run(history.record_scan(scan_id, "text", "sync", "default", "public", [], source={}))
    assert asyncio.run(history.get_scan(scan_id)) is not None

    deleted = asyncio.run(history.delete_scan(scan_id))
    assert deleted is True
    assert asyncio.run(history.get_scan(scan_id)) is None


@requires_db
def test_delete_scan_returns_false_for_unknown_id():
    assert asyncio.run(history.delete_scan(str(uuid.uuid4()))) is False
