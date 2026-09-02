import uuid

import pytest
from fastapi.testclient import TestClient

from api import config
from api.main import app
from api.tests.test_scan_history_endpoints import requires_db

client = TestClient(app)


def _auth_headers(monkeypatch) -> dict:
    monkeypatch.setattr(config, "API_KEY", "test-key")
    return {"X-API-Key": "test-key"}


@requires_db
def test_flag_false_positive_is_saved_and_listed(monkeypatch):
    headers = _auth_headers(monkeypatch)
    scan_response = client.post(
        "/scan", json={"text": "My CNIC is 42101-1234567-1."}, headers=headers
    )
    assert scan_response.status_code == 200
    body = scan_response.json()
    scan_id = body["scan_id"]
    match_index = next(i for i, m in enumerate(body["matches"]) if m["type"] == "CNIC")

    flag_response = client.post(
        "/false-positives", json={"scan_id": scan_id, "match_index": match_index}, headers=headers
    )
    assert flag_response.status_code == 200
    flagged = flag_response.json()
    assert flagged["scan_id"] == scan_id
    assert flagged["match_index"] == match_index
    assert flagged["detector_type"] == "CNIC"
    assert flagged["confidence"] == "high"
    assert flagged["flagged_by"] == "api-key"
    # The matched value itself is never part of the request or the stored
    # record - there is no field for it anywhere in this response.
    assert "text" not in flagged
    assert "value" not in flagged
    assert all("42101" not in str(v) for v in flagged.values())

    listing = client.get("/false-positives?limit=10", headers=headers)
    assert listing.status_code == 200
    rows = listing.json()["false_positives"]
    matching = [r for r in rows if r["id"] == flagged["id"]]
    assert len(matching) == 1
    assert matching[0]["scan_id"] == scan_id
    assert all("42101" not in str(v) for v in matching[0].values())


@requires_db
def test_flag_false_positive_is_idempotent_for_same_match(monkeypatch):
    headers = _auth_headers(monkeypatch)
    scan_response = client.post(
        "/scan", json={"text": "My CNIC is 42101-1234567-1."}, headers=headers
    )
    body = scan_response.json()
    scan_id = body["scan_id"]
    match_index = next(i for i, m in enumerate(body["matches"]) if m["type"] == "CNIC")

    first = client.post(
        "/false-positives", json={"scan_id": scan_id, "match_index": match_index}, headers=headers
    )
    second = client.post(
        "/false-positives", json={"scan_id": scan_id, "match_index": match_index}, headers=headers
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]


def test_flag_false_positive_rejects_malformed_scan_id():
    response = client.post("/false-positives", json={"scan_id": "not-a-uuid", "match_index": 0})
    assert response.status_code == 400


@requires_db
def test_flag_false_positive_404s_for_unknown_scan():
    response = client.post("/false-positives", json={"scan_id": str(uuid.uuid4()), "match_index": 0})
    assert response.status_code == 404


@requires_db
def test_flag_false_positive_400s_for_out_of_range_match_index(monkeypatch):
    headers = _auth_headers(monkeypatch)
    scan_response = client.post("/scan", json={"text": "Nothing sensitive here."}, headers=headers)
    scan_id = scan_response.json()["scan_id"]

    response = client.post(
        "/false-positives", json={"scan_id": scan_id, "match_index": 99}, headers=headers
    )
    assert response.status_code == 400
