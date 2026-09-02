import asyncio
import base64
import uuid

from cryptography.fernet import Fernet

from api import config, crypto, history, jobs, schedules, tasks
from api.db import get_pool
from api.schedules import InvalidSchedule
from api.tasks import scan_file_task
from api.tests.test_jobs import requires_db
from api.tests.test_jobs_endpoint import requires_redis
from api.tests.test_scan_db import TEST_DSN


def _run(coro):
    # Explicitly closes this loop's connection pool right after the test body
    # finishes, instead of leaving it for GC to eventually collect (asyncpg
    # pools have no deterministic __del__ timing). This file adds 13 more
    # asyncio.run()-per-test loops/pools on top of an already sizeable suite -
    # reproduced TooManyConnectionsError against the real Postgres container
    # (max_connections=100) when running the full suite without this, even
    # though each individual test already followed the
    # one-asyncio.run-per-test discipline documented in test_custom_patterns.py.
    async def _wrapped():
        try:
            return await coro
        finally:
            pool = await get_pool()
            await pool.close()

    return asyncio.run(_wrapped())


# Same reasoning as test_custom_patterns.py: one asyncio.run() per test (even
# when the body does several awaits), and every test that creates a row
# deletes it in a `finally` block, to avoid both TooManyConnectionsError from
# many short-lived loops/pools and leftover junk rows in the real dev DB.


async def _force_due(schedule_id: str) -> None:
    """Test-only helper: pushes a freshly-created schedule's next_run_at into
    the past so claim_schedule()/due_schedule_ids() treat it as due, without
    waiting out a real interval."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE scheduled_scans SET next_run_at = now() - interval '1 minute' WHERE id = $1",
            uuid.UUID(schedule_id),
        )


@requires_db
def test_create_and_list_s3_schedule():
    async def _test():
        created = await schedules.create_schedule(
            "s3", "default", 60, {"bucket": "argus-test", "key": "notes.txt"}
        )
        try:
            assert created["scan_type"] == "s3"
            assert created["enabled"] is True
            assert created["config"] == {"bucket": "argus-test", "key": "notes.txt"}
            assert created["next_run_at"] > created["created_at"]

            rows = await schedules.list_schedules()
            assert any(r["id"] == created["id"] for r in rows)
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_create_s3_prefix_schedule():
    async def _test():
        created = await schedules.create_schedule(
            "s3_prefix", "default", 30, {"bucket": "argus-test", "prefix": "docs/", "max_objects": 100}
        )
        try:
            assert created["scan_type"] == "s3_prefix"
            assert created["config"]["prefix"] == "docs/"
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_create_s3_schedule_requires_bucket_and_key():
    async def _test():
        try:
            await schedules.create_schedule("s3", "default", 60, {"bucket": "argus-test"})
            assert False, "expected InvalidSchedule"
        except InvalidSchedule as exc:
            assert "bucket and a key" in str(exc)

    _run(_test())


@requires_db
def test_create_file_schedule():
    async def _test():
        created = await schedules.create_schedule(
            "file", "default", 60, {}, file_content=b"CNIC 42101-1234567-1", filename="notes.txt"
        )
        try:
            assert created["scan_type"] == "file"
            # never exposed via the public row shape, even right after creation
            assert "file_content" not in created
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_create_file_schedule_requires_content():
    async def _test():
        try:
            await schedules.create_schedule("file", "default", 60, {}, filename="notes.txt")
            assert False, "expected InvalidSchedule"
        except InvalidSchedule as exc:
            assert "uploaded file" in str(exc)

    _run(_test())


@requires_db
def test_create_db_schedule_fails_clearly_without_encryption_key(monkeypatch):
    monkeypatch.setattr(config, "SCHEDULE_ENCRYPTION_KEY", None)

    async def _test():
        try:
            await schedules.create_schedule(
                "db", "default", 60, {"table": "customers"}, dsn="postgresql://u:p@host/db"
            )
            assert False, "expected InvalidSchedule"
        except InvalidSchedule as exc:
            assert "SCHEDULE_ENCRYPTION_KEY" in str(exc)

    _run(_test())


@requires_db
def test_create_db_schedule_encrypts_dsn_and_never_returns_it(monkeypatch):
    monkeypatch.setattr(config, "SCHEDULE_ENCRYPTION_KEY", Fernet.generate_key().decode())

    async def _test():
        dsn = "postgresql://u:p@host/db"
        created = await schedules.create_schedule(
            "db", "default", 60, {"table": "customers", "columns": ["notes"]}, dsn=dsn
        )
        try:
            assert "dsn_encrypted" not in created
            assert "dsn" not in created

            rows = await schedules.list_schedules()
            assert all("dsn_encrypted" not in r for r in rows)

            # only the firing path (claim_schedule) ever sees the raw column,
            # and only in encrypted form until explicitly decrypted
            claimed = await schedules.claim_schedule(created["id"])
            assert claimed is None  # not due yet
            await _force_due(created["id"])
            claimed = await schedules.claim_schedule(created["id"])
            assert claimed is not None
            assert crypto.decrypt_dsn(claimed["dsn_encrypted"]) == dsn
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_create_db_discover_schedule_needs_no_table(monkeypatch):
    # Unlike "db", a "db_discover" schedule never names a table up front -
    # every table comes from the database's own catalog at firing time.
    monkeypatch.setattr(config, "SCHEDULE_ENCRYPTION_KEY", Fernet.generate_key().decode())

    async def _test():
        dsn = "postgresql://u:p@host/db"
        created = await schedules.create_schedule(
            "db_discover", "default", 60, {"max_tables": 50, "limit": 500}, dsn=dsn
        )
        try:
            assert created["scan_type"] == "db_discover"
            assert created["config"] == {"max_tables": 50, "limit": 500}
            assert "dsn_encrypted" not in created
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_create_db_discover_schedule_requires_dsn():
    async def _test():
        try:
            await schedules.create_schedule("db_discover", "default", 60, {})
            assert False, "expected InvalidSchedule"
        except InvalidSchedule as exc:
            assert "connection string" in str(exc)

    _run(_test())


@requires_db
def test_create_folder_schedule_needs_no_dsn_or_table():
    async def _test():
        created = await schedules.create_schedule("folder", "default", 60, {"path": "customers", "max_files": 100})
        try:
            assert created["scan_type"] == "folder"
            assert created["config"] == {"path": "customers", "max_files": 100}
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_interval_minutes_floor_is_enforced():
    async def _test():
        try:
            await schedules.create_schedule("s3", "default", 1, {"bucket": "b", "key": "k"})
            assert False, "expected InvalidSchedule"
        except InvalidSchedule as exc:
            assert "at least" in str(exc)

    _run(_test())


@requires_db
def test_claim_schedule_only_fires_once_per_due_period():
    async def _test():
        created = await schedules.create_schedule("s3", "default", 5, {"bucket": "b", "key": "k"})
        try:
            await _force_due(created["id"])
            first = await schedules.claim_schedule(created["id"])
            assert first is not None
            # claim advances next_run_at into the future in the same statement,
            # so an overlapping/second claim of the same still-due-looking row
            # comes back empty instead of firing twice.
            second = await schedules.claim_schedule(created["id"])
            assert second is None
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_update_schedule_toggle_and_interval():
    async def _test():
        created = await schedules.create_schedule("s3", "default", 60, {"bucket": "b", "key": "k"})
        try:
            disabled = await schedules.update_schedule(created["id"], enabled=False)
            assert disabled["enabled"] is False

            updated = await schedules.update_schedule(created["id"], interval_minutes=120)
            assert updated["interval_minutes"] == 120
            assert updated["enabled"] is False  # untouched field keeps its value
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_reenabling_schedule_recomputes_next_run_at():
    async def _test():
        created = await schedules.create_schedule("s3", "default", 60, {"bucket": "b", "key": "k"})
        try:
            await schedules.update_schedule(created["id"], enabled=False)
            await _force_due(created["id"])  # simulate a long pause with a backlogged next_run_at

            resumed = await schedules.update_schedule(created["id"], enabled=True)
            # re-enabling must not leave next_run_at in the past - no
            # immediate catch-up fire for a schedule that was paused a while
            assert resumed["next_run_at"] > resumed["created_at"]
            due_ids = await schedules.due_schedule_ids()
            assert created["id"] not in due_ids
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_delete_schedule():
    async def _test():
        created = await schedules.create_schedule("s3", "default", 60, {"bucket": "b", "key": "k"})
        assert await schedules.delete_schedule(created["id"]) is True
        assert await schedules.delete_schedule(created["id"]) is False
        assert await schedules.get_schedule(created["id"]) is None

    _run(_test())


@requires_db
@requires_redis
def test_poll_scheduled_scans_enqueues_a_job_for_a_due_schedule():
    async def _test():
        created = await schedules.create_schedule(
            "s3", "default", 5, {"bucket": "argus-test", "key": "does-not-exist.txt"}
        )
        try:
            await _force_due(created["id"])
            # Calls the async orchestration function directly rather than the
            # sync Celery-task wrapper (poll_scheduled_scans_task), which
            # bridges into a *new* event loop via _run_coro - that bridge is
            # only safe to call from a real (non-async) Celery task context,
            # not from inside this test's own running loop. This only needs
            # Redis to enqueue the underlying scan task, not a running worker
            # to execute it - the thing under test is the poll/claim/record
            # orchestration, not the scan itself.
            await tasks._poll_scheduled_scans()

            refreshed = await schedules.get_schedule(created["id"])
            assert refreshed["last_run_status"] == "enqueued"
            assert refreshed["last_job_id"] is not None

            job_row = await jobs.get_job(refreshed["last_job_id"])
            assert job_row is not None
            assert job_row["scan_type"] == "s3"
            assert job_row["source"] == {"bucket": "argus-test", "key": "does-not-exist.txt"}
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
@requires_redis
def test_poll_scheduled_scans_enqueues_a_db_discover_job(monkeypatch):
    monkeypatch.setattr(config, "SCHEDULE_ENCRYPTION_KEY", Fernet.generate_key().decode())

    async def _test():
        created = await schedules.create_schedule(
            "db_discover", "default", 5, {"max_tables": 50, "limit": 500}, dsn=TEST_DSN
        )
        try:
            await _force_due(created["id"])
            await tasks._poll_scheduled_scans()

            refreshed = await schedules.get_schedule(created["id"])
            assert refreshed["last_run_status"] == "enqueued"
            assert refreshed["last_job_id"] is not None

            job_row = await jobs.get_job(refreshed["last_job_id"])
            assert job_row is not None
            assert job_row["scan_type"] == "db_discover"
            assert job_row["source"] == {"max_tables": 50}
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
def test_completed_scheduled_scan_is_visible_via_last_job_id():
    # This is the data contract the dashboard's Home page "Active scans"
    # panel relies on for its scheduled-scan notifications (see
    # dashboard/src/hooks/useScheduledScanNotifications.ts): once a
    # schedule's last_job_id shows up in scan_history, that run has actually
    # finished (not just been enqueued - last_run_status alone only reflects
    # the enqueue), and the classification the notification shows is ready.
    # Runs the scan task synchronously with an explicit task_id, like
    # api/tests/test_tasks.py, instead of going through the real Celery
    # broker (@requires_redis) - the thing under test is the schedule <->
    # scan_history join, not the queue itself. scan_file_task.apply() must be
    # called outside of any _run()-wrapped coroutine: internally it drives
    # its own persistent loop (api/tasks.py's _run_coro) via
    # run_until_complete, which asyncio refuses while *any* loop - even a
    # different one - is already running on this thread, exactly the
    # situation an outer asyncio.run() would create.
    async def _claim():
        created = await schedules.create_schedule(
            "file", "default", 5, {}, file_content=b"My CNIC is 42101-1234567-1.", filename="notes.txt"
        )
        await _force_due(created["id"])
        claimed = await schedules.claim_schedule(created["id"])
        assert claimed is not None
        return created, claimed

    created, claimed = _run(_claim())

    content_b64 = base64.b64encode(claimed["file_content"]).decode("ascii")
    task_id = str(uuid.uuid4())
    scan_file_task.apply(task_id=task_id, args=(claimed["filename"], content_b64, claimed["policy"])).get()

    async def _verify():
        try:
            await jobs.record_job(task_id, "file", claimed["policy"], source={"filename": claimed["filename"]})
            await schedules.mark_run_result(created["id"], "enqueued", None, task_id)

            refreshed = await schedules.get_schedule(created["id"])
            assert refreshed["last_job_id"] == task_id
            assert refreshed["last_run_status"] == "enqueued"

            scan_row = await history.get_scan(task_id)
            assert scan_row is not None
            assert scan_row["scan_type"] == "file"
            assert scan_row["classification"] == "restricted"
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_verify())


@requires_db
def test_schedule_with_no_completed_run_yet_has_no_matching_scan_history_row():
    # The flip side of the test above - a schedule that's never fired (or
    # whose enqueue failed) has no last_job_id to look up at all, so the
    # notification hook has nothing to show for it. Confirms the "not
    # resolved yet" case the hook treats as "skip this round" is exactly
    # what a fresh schedule looks like, not a bug in the lookup itself.
    async def _test():
        created = await schedules.create_schedule("s3", "default", 60, {"bucket": "b", "key": "k"})
        try:
            assert created["last_job_id"] is None
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())


@requires_db
@requires_redis
def test_poll_scheduled_scans_enqueues_a_folder_job(monkeypatch):
    # LOCAL_SCAN_ROOT doesn't need to be set for this - firing only enqueues
    # the task (see api/tasks.py's scan_folder_task, which checks it itself
    # once the worker actually picks the job up); this test only covers the
    # poll/claim/record orchestration, same scope as its s3/db_discover
    # siblings above.
    async def _test():
        created = await schedules.create_schedule("folder", "default", 5, {"path": "customers", "max_files": 100})
        try:
            await _force_due(created["id"])
            await tasks._poll_scheduled_scans()

            refreshed = await schedules.get_schedule(created["id"])
            assert refreshed["last_run_status"] == "enqueued"
            assert refreshed["last_job_id"] is not None

            job_row = await jobs.get_job(refreshed["last_job_id"])
            assert job_row is not None
            assert job_row["scan_type"] == "folder"
            assert job_row["source"] == {"path": "customers", "max_files": 100}
        finally:
            await schedules.delete_schedule(created["id"])

    _run(_test())
