import asyncio
import os
import uuid

import asyncpg
import pytest
from fastapi.testclient import TestClient

from api import config
from api.main import app

client = TestClient(app)


# POST /scan is gated by require_role("admin") - see api/tests/test_scan.py's
# comment. Authenticate via the shared API key for the two calls below.
def _auth_headers(monkeypatch) -> dict:
    monkeypatch.setattr(config, "API_KEY", "test-key")
    return {"X-API-Key": "test-key"}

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
def test_sync_scan_is_recorded_and_retrievable(monkeypatch):
    headers = _auth_headers(monkeypatch)
    scan_response = client.post(
        "/scan", json={"text": "My CNIC is 42101-1234567-1."}, headers=headers
    )
    assert scan_response.status_code == 200
    scan_id = scan_response.json()["scan_id"]

    detail = client.get(f"/scans/{scan_id}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == scan_id
    assert body["scan_type"] == "text"
    assert body["mode"] == "sync"
    assert body["classification"] == "restricted"
    cnic_matches = [m for m in body["matches"] if m["type"] == "CNIC"]
    assert len(cnic_matches) == 1
    assert "text" not in cnic_matches[0]  # matched value must never come back through the API either

    listing = client.get("/scans?limit=10&scan_type=text", headers=headers)
    assert listing.status_code == 200
    ids = {row["id"] for row in listing.json()["scans"]}
    assert scan_id in ids


def test_get_scan_history_rejects_malformed_id():
    response = client.get("/scans/not-a-uuid")
    assert response.status_code == 400


@requires_db
def test_get_scan_history_404s_for_unknown_id():
    response = client.get(f"/scans/{uuid.uuid4()}")
    assert response.status_code == 404


@requires_db
def test_delete_scan_history_removes_it(monkeypatch):
    headers = _auth_headers(monkeypatch)
    scan_response = client.post(
        "/scan", json={"text": "Nothing sensitive here."}, headers=headers
    )
    scan_id = scan_response.json()["scan_id"]
    assert client.get(f"/scans/{scan_id}", headers=headers).status_code == 200

    delete_response = client.delete(f"/scans/{scan_id}", headers=headers)
    assert delete_response.status_code == 200
    assert delete_response.json() == {"deleted": True, "id": scan_id}

    assert client.get(f"/scans/{scan_id}", headers=headers).status_code == 404


def test_delete_scan_history_rejects_malformed_id():
    response = client.delete("/scans/not-a-uuid")
    assert response.status_code == 400


@requires_db
def test_delete_scan_history_404s_for_unknown_id():
    response = client.delete(f"/scans/{uuid.uuid4()}")
    assert response.status_code == 404
