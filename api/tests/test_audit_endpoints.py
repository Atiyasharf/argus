import uuid

from fastapi.testclient import TestClient

from api import config
from api.main import app
from api.tests.test_scan_history_endpoints import requires_db

client = TestClient(app)


def _auth_headers(monkeypatch) -> dict:
    monkeypatch.setattr(config, "API_KEY", "test-key")
    return {"X-API-Key": "test-key"}


def _unique_name(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}".upper()


@requires_db
def test_creating_a_pattern_writes_an_audit_entry(monkeypatch):
    headers = _auth_headers(monkeypatch)
    name = _unique_name("audit_pattern")
    created = client.post(
        "/patterns", json={"name": name, "pattern": r"\d{4}", "tier": "internal"}, headers=headers
    ).json()
    try:
        entries = client.get("/audit-log?limit=50", headers=headers).json()["entries"]
        matching = [e for e in entries if e["resource_id"] == created["id"]]
        assert len(matching) == 1
        assert matching[0]["action"] == "pattern.create"
        assert matching[0]["resource_type"] == "pattern"
        assert matching[0]["actor"] == "api-key"
        assert matching[0]["details"] == {"name": name}
    finally:
        client.delete(f"/patterns/{created['id']}", headers=headers)


@requires_db
def test_deleting_a_policy_writes_an_audit_entry(monkeypatch):
    headers = _auth_headers(monkeypatch)
    name = _unique_name("audit_policy").lower()
    created = client.post("/policies", json={"name": name, "tiers": {}}, headers=headers).json()

    delete_resp = client.delete(f"/policies/{created['id']}", headers=headers)
    assert delete_resp.status_code == 200

    entries = client.get("/audit-log?limit=50", headers=headers).json()["entries"]
    matching = [e for e in entries if e["resource_id"] == created["id"] and e["action"] == "policy.delete"]
    assert len(matching) == 1
    assert matching[0]["resource_type"] == "policy"


@requires_db
def test_restoring_a_backup_writes_an_audit_entry(monkeypatch):
    import json

    headers = _auth_headers(monkeypatch)
    response = client.post(
        "/backup/restore",
        files={"file": ("backup.json", json.dumps({"custom_patterns": [], "custom_policies": []}), "application/json")},
        headers=headers,
    )
    assert response.status_code == 200

    entries = client.get("/audit-log?limit=1", headers=headers).json()["entries"]
    assert entries[0]["action"] == "backup.restore"
    assert entries[0]["resource_type"] == "backup"
    assert entries[0]["details"] == {"patterns_created": 0, "policies_created": 0}


def test_audit_log_requires_admin():
    response = client.get("/audit-log")
    assert response.status_code == 401
