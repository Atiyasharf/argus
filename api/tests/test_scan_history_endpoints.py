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
def test_scan_stats_are_aggregate_not_derived_from_a_capped_list(monkeypatch):
    # GET /scans caps `limit` at 200 server-side (see api/main.py) - stats
    # must come from a real COUNT(*), not a fetched page's length, or a
    # dashboard deriving totals from it would stop growing past 200 real
    # rows. Asserted as a delta against the shared table (other tests write
    # rows too), not an exact count.
    headers = _auth_headers(monkeypatch)
    before = client.get("/scans/stats", headers=headers).json()

    scan_response = client.post("/scan", json={"text": "nothing sensitive here at all"}, headers=headers)
    assert scan_response.status_code == 200
    assert scan_response.json()["classification"] == "public"

    after = client.get("/scans/stats", headers=headers).json()
    assert after["total"] == after["restricted"] + after["confidential"] + after["internal"] + after["public"]
    assert after["total"] == before["total"] + 1
    assert after["public"] == before["public"] + 1


@requires_db
def test_match_totals_count_individual_matches_not_scan_rollups(monkeypatch):
    # A scan's own `classification` is only its single highest-tier match
    # (engine/policy's overall_tier) - one scan with both a CNIC (restricted)
    # and an NTN (confidential) counts entirely as `restricted` in the
    # per-scan stats above, hiding the NTN match. match_totals counts that
    # NTN too, regardless of the scan's own rollup.
    headers = _auth_headers(monkeypatch)
    before = client.get("/scans/stats", headers=headers).json()["match_totals"]

    scan_response = client.post(
        "/scan",
        json={"text": "CNIC 42101-1234567-1 and NTN 1234567 (FBR) in the same record."},
        headers=headers,
    )
    assert scan_response.status_code == 200
    body = scan_response.json()
    assert body["classification"] == "restricted"  # CNIC wins the scan-level rollup
    match_tiers = {m["type"]: m["sensitivity"] for m in body["matches"]}
    assert match_tiers["CNIC"] == "restricted"
    assert match_tiers["NTN"] == "confidential"

    after = client.get("/scans/stats", headers=headers).json()["match_totals"]
    assert after["restricted"] == before["restricted"] + 1
    assert after["confidential"] == before["confidential"] + 1


@requires_db
def test_get_scan_history_404s_for_unknown_id():
    response = client.get(f"/scans/{uuid.uuid4()}")
    assert response.status_code == 404


@requires_db
def test_data_map_endpoint_returns_sources_with_findings(monkeypatch):
    headers = _auth_headers(monkeypatch)
    scan_response = client.post(
        "/scan/file",
        files={"file": ("argus_data_map_endpoint_test.txt", b"CNIC 42101-1234567-1 in this file.", "text/plain")},
        headers=headers,
    )
    assert scan_response.status_code == 200

    response = client.get("/data-map", headers=headers)
    assert response.status_code == 200
    sources = response.json()["sources"]
    matching = [s for s in sources if s["source_key"] == "argus_data_map_endpoint_test.txt"]
    assert len(matching) == 1
    assert matching[0]["source_kind"] == "file"
    assert matching[0]["classification"] == "restricted"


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
