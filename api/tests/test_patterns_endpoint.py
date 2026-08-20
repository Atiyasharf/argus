import uuid

import pytest
from fastapi.testclient import TestClient

from api import config
from api.main import app
from api.tests.test_jobs import requires_db


# POST /scan is gated by require_role("admin") - see api/tests/test_scan.py's
# comment. Authenticate via the shared API key for the two calls below.
def _auth_headers(monkeypatch) -> dict:
    monkeypatch.setattr(config, "API_KEY", "test-key")
    return {"X-API-Key": "test-key"}


@pytest.fixture(scope="module")
def client():
    # `with TestClient(app) as client:` (not a bare `TestClient(app)`) reuses
    # one event loop - and so one api/db.py connection pool - for every
    # request made through it, instead of each request getting its own
    # fresh loop/pool. This file makes ~16 requests across its tests; at one
    # pool per request (min_size=1 each), that was enough extra connections,
    # combined with the rest of the suite, to push the real Postgres
    # container past max_connections (100) - a reproduced
    # TooManyConnectionsError, not a hypothetical concern.
    with TestClient(app) as c:
        yield c


def _unique_name() -> str:
    return f"TEST_PATTERN_{uuid.uuid4().hex[:12].upper()}"


@requires_db
def test_create_list_and_delete_pattern_via_http(client):
    name = _unique_name()
    create_resp = client.post("/patterns", json={"name": name, "pattern": r"EMP-\d{6}", "tier": "confidential"})
    assert create_resp.status_code == 200
    body = create_resp.json()
    assert body["name"] == name
    assert body["enabled"] is True
    pattern_id = body["id"]

    list_resp = client.get("/patterns")
    assert list_resp.status_code == 200
    assert any(p["id"] == pattern_id for p in list_resp.json()["patterns"])

    delete_resp = client.delete(f"/patterns/{pattern_id}")
    assert delete_resp.status_code == 200
    assert delete_resp.json() == {"deleted": True, "id": pattern_id}

    delete_again = client.delete(f"/patterns/{pattern_id}")
    assert delete_again.status_code == 404


@requires_db
def test_create_pattern_with_invalid_regex_returns_400(client):
    resp = client.post("/patterns", json={"name": _unique_name(), "pattern": "(?=foo)bar", "tier": "internal"})
    assert resp.status_code == 400
    assert "lookahead" in resp.json()["detail"]


@requires_db
def test_create_pattern_with_bad_name_returns_400(client):
    resp = client.post("/patterns", json={"name": "not valid!", "pattern": r"\d+", "tier": "internal"})
    assert resp.status_code == 400


@requires_db
def test_toggle_pattern_via_http(client):
    name = _unique_name()
    created = client.post("/patterns", json={"name": name, "pattern": r"\d{4}", "tier": "internal"}).json()
    try:
        off = client.patch(f"/patterns/{created['id']}", json={"enabled": False})
        assert off.status_code == 200
        assert off.json()["enabled"] is False

        on = client.patch(f"/patterns/{created['id']}", json={"enabled": True})
        assert on.status_code == 200
        assert on.json()["enabled"] is True
    finally:
        client.delete(f"/patterns/{created['id']}")


@requires_db
def test_edit_pattern_name_and_regex_via_http(client):
    old_name = _unique_name()
    new_name = _unique_name()
    created = client.post("/patterns", json={"name": old_name, "pattern": r"\d{4}", "tier": "internal"}).json()
    try:
        resp = client.patch(
            f"/patterns/{created['id']}",
            json={"name": new_name, "pattern": r"\d{6}", "tier": "restricted"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["name"] == new_name
        assert body["pattern"] == r"\d{6}"
        assert body["tier"] == "restricted"
        assert body["enabled"] is True  # untouched
    finally:
        client.delete(f"/patterns/{created['id']}")


@requires_db
def test_edit_pattern_with_unsafe_regex_returns_400(client):
    name = _unique_name()
    created = client.post("/patterns", json={"name": name, "pattern": r"\d{4}", "tier": "internal"}).json()
    try:
        resp = client.patch(f"/patterns/{created['id']}", json={"pattern": "(?=foo)bar"})
        assert resp.status_code == 400
        assert "lookahead" in resp.json()["detail"]
    finally:
        client.delete(f"/patterns/{created['id']}")


@requires_db
def test_toggle_unknown_pattern_returns_404(client):
    resp = client.patch(f"/patterns/{uuid.uuid4()}", json={"enabled": True})
    assert resp.status_code == 404


@requires_db
def test_delete_unknown_pattern_returns_404(client):
    resp = client.delete(f"/patterns/{uuid.uuid4()}")
    assert resp.status_code == 404


@requires_db
def test_invalid_pattern_id_returns_400(client):
    resp = client.delete("/patterns/not-a-uuid")
    assert resp.status_code == 400


@requires_db
def test_scan_applies_a_custom_pattern_end_to_end(client, monkeypatch):
    name = _unique_name()
    created = client.post("/patterns", json={"name": name, "pattern": r"EMP-\d{6}", "tier": "restricted"}).json()

    try:
        resp = client.post(
            "/scan", json={"text": "Employee record: EMP-123456"}, headers=_auth_headers(monkeypatch)
        )
        assert resp.status_code == 200
        body = resp.json()
        custom_matches = [m for m in body["matches"] if m["type"] == name]
        assert len(custom_matches) == 1
        assert custom_matches[0]["text"] == "EMP-123456"
        assert custom_matches[0]["sensitivity"] == "restricted"
        assert body["classification"] == "restricted"
    finally:
        client.delete(f"/patterns/{created['id']}")


@requires_db
def test_disabled_pattern_is_not_applied_to_scans(client, monkeypatch):
    name = _unique_name()
    created = client.post("/patterns", json={"name": name, "pattern": r"EMP-\d{6}", "tier": "restricted"}).json()
    client.patch(f"/patterns/{created['id']}", json={"enabled": False})

    try:
        resp = client.post(
            "/scan", json={"text": "Employee record: EMP-123456"}, headers=_auth_headers(monkeypatch)
        )
        assert resp.status_code == 200
        body = resp.json()
        assert not any(m["type"] == name for m in body["matches"])
    finally:
        client.delete(f"/patterns/{created['id']}")
