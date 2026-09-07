import asyncio
import uuid

from api import audit
from api.db import get_pool
from api.tests.test_scan_history_endpoints import requires_db


def _run(coro):
    async def _wrapped():
        try:
            return await coro
        finally:
            pool = await get_pool()
            await pool.close()

    return asyncio.run(_wrapped())


@requires_db
def test_record_and_list_action():
    async def _test():
        resource_id = str(uuid.uuid4())
        await audit.record_action(
            "pattern.create", "pattern", "someone@example.com", resource_id=resource_id, details={"name": "EMPLOYEE_ID"}
        )

        rows = await audit.list_actions(limit=50)
        matching = [r for r in rows if r["resource_id"] == resource_id]
        assert len(matching) == 1
        assert matching[0]["action"] == "pattern.create"
        assert matching[0]["resource_type"] == "pattern"
        assert matching[0]["actor"] == "someone@example.com"
        assert matching[0]["details"] == {"name": "EMPLOYEE_ID"}

    _run(_test())


@requires_db
def test_record_action_without_resource_id_or_details():
    async def _test():
        await audit.record_action("backup.download_database", "backup", "api-key")

        rows = await audit.list_actions(limit=1)
        assert rows[0]["action"] == "backup.download_database"
        assert rows[0]["resource_id"] is None
        assert rows[0]["details"] == {}

    _run(_test())


def test_record_action_never_raises_when_db_unreachable(monkeypatch):
    async def _broken_pool():
        raise ConnectionError("could not connect")

    monkeypatch.setattr("api.audit.get_pool", _broken_pool)

    async def _test():
        # Should not raise, same fire-and-forget contract as history.record_scan.
        await audit.record_action("pattern.create", "pattern", "someone@example.com")

    asyncio.run(_test())
