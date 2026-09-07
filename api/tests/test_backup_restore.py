import asyncio
import json
import uuid

from fastapi.testclient import TestClient

from api import backup, config, custom_patterns, custom_policies
from api.db import get_pool
from api.main import app
from api.tests.test_scan_history_endpoints import requires_db

client = TestClient(app)


def _run(coro):
    # Same one-asyncio.run()-per-test discipline as api/tests/test_schedules.py.
    async def _wrapped():
        try:
            return await coro
        finally:
            pool = await get_pool()
            await pool.close()

    return asyncio.run(_wrapped())


def _auth_headers(monkeypatch) -> dict:
    monkeypatch.setattr(config, "API_KEY", "test-key")
    return {"X-API-Key": "test-key"}


def _unique_name(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}".upper()


@requires_db
def test_import_backup_creates_new_pattern_and_policy():
    async def _test():
        pattern_name = _unique_name("restore_test_pattern")
        policy_name = _unique_name("restore_test_policy").lower()
        data = {
            "custom_patterns": [{"name": pattern_name, "pattern": "FOO-[0-9]{4}", "tier": "confidential", "enabled": True}],
            "custom_policies": [{"name": policy_name, "tiers": {"CNIC": "restricted"}}],
        }

        result = await backup.import_backup(data)
        assert result["patterns"] == {"created": 1, "skipped": 0, "errors": []}
        assert result["policies"] == {"created": 1, "skipped": 0, "errors": []}

        pattern_names = {row["name"] for row in await custom_patterns.list_patterns()}
        policy_names = {row["name"] for row in await custom_policies.list_policies()}
        assert pattern_name in pattern_names
        assert policy_name in policy_names

    _run(_test())


@requires_db
def test_import_backup_is_idempotent_on_rerun():
    async def _test():
        pattern_name = _unique_name("restore_idempotent")
        data = {"custom_patterns": [{"name": pattern_name, "pattern": "BAR-[0-9]{4}", "tier": "internal"}]}

        first = await backup.import_backup(data)
        second = await backup.import_backup(data)

        assert first["patterns"]["created"] == 1
        assert second["patterns"] == {"created": 0, "skipped": 1, "errors": []}

    _run(_test())


@requires_db
def test_import_backup_preserves_disabled_state():
    async def _test():
        pattern_name = _unique_name("restore_disabled")
        data = {"custom_patterns": [{"name": pattern_name, "pattern": "BAZ-[0-9]{4}", "tier": "public", "enabled": False}]}

        await backup.import_backup(data)

        rows = await custom_patterns.list_patterns()
        restored = next(row for row in rows if row["name"] == pattern_name)
        assert restored["enabled"] is False

    _run(_test())


@requires_db
def test_import_backup_records_error_for_malformed_pattern():
    async def _test():
        data = {"custom_patterns": [{"name": _unique_name("bad"), "pattern": "(unterminated", "tier": "public"}]}
        result = await backup.import_backup(data)
        assert result["patterns"]["created"] == 0
        assert result["patterns"]["skipped"] == 0
        assert len(result["patterns"]["errors"]) == 1

    _run(_test())


@requires_db
def test_import_backup_handles_missing_keys_gracefully():
    async def _test():
        # e.g. a scans-only-scoped backup, with no custom_patterns/custom_policies at all.
        result = await backup.import_backup({"generated_at": "now", "scope": "scans", "scans": []})
        assert result["patterns"]["created"] == 0
        assert result["policies"]["created"] == 0

    _run(_test())


@requires_db
def test_restore_backup_endpoint_round_trips_a_downloaded_backup(monkeypatch):
    headers = _auth_headers(monkeypatch)
    pattern_name = _unique_name("endpoint_restore")

    async def _seed():
        return await custom_patterns.create_pattern(pattern_name, "QUX-[0-9]{4}", "confidential")

    _run(_seed())

    downloaded = client.get("/backup?scope=policies", headers=headers)
    assert downloaded.status_code == 200
    payload = downloaded.json()
    assert any(p["name"] == pattern_name for p in payload["custom_patterns"])

    # Restoring the same downloaded backup should find everything already
    # present and skip it, not error or duplicate.
    response = client.post(
        "/backup/restore",
        files={"file": ("backup.json", json.dumps(payload), "application/json")},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["patterns"]["skipped"] >= 1


def test_restore_backup_rejects_non_json_file(monkeypatch):
    headers = _auth_headers(monkeypatch)
    response = client.post(
        "/backup/restore",
        files={"file": ("backup.json", b"not json at all", "application/json")},
        headers=headers,
    )
    assert response.status_code == 400
