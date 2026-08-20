from fastapi.testclient import TestClient

from api import config
from api.main import app

client = TestClient(app)

# POST /scan is gated by require_role("admin") (see api/auth.py,
# claude_code_user_management_prompt.md) with no open-by-default fallback -
# every test here authenticates via the shared API key, same pattern as
# api/tests/test_auth.py, since these tests are about detector/classification
# behavior, not auth itself (that's api/tests/test_keycloak_auth.py's job).


def _auth_headers(monkeypatch) -> dict:
    monkeypatch.setattr(config, "API_KEY", "test-key")
    return {"X-API-Key": "test-key"}


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_scan_detects_cnic_with_context(monkeypatch):
    response = client.post(
        "/scan", json={"text": "My CNIC is 42101-1234567-1."}, headers=_auth_headers(monkeypatch)
    )
    assert response.status_code == 200
    matches = response.json()["matches"]
    cnic_matches = [m for m in matches if m["type"] == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0]["text"] == "42101-1234567-1"
    assert cnic_matches[0]["confidence"] == "high"
    assert cnic_matches[0]["sensitivity"] == "restricted"
    assert response.json()["classification"] == "restricted"
    # The trailing "1234567-1" also matches the NTN detector's pattern, but
    # detect_all suppresses it: CNIC's High-confidence match fully contains
    # NTN's Low-confidence one, so this doesn't show up as a second, spurious
    # finding about the same digits.
    assert "NTN" not in {m["type"] for m in matches}


def test_scan_detects_multiple_types(monkeypatch):
    text = "CNIC: 42101-1234567-1, mobile: 0300-1234567."
    response = client.post("/scan", json={"text": text}, headers=_auth_headers(monkeypatch))
    assert response.status_code == 200
    body = response.json()
    types = {m["type"] for m in body["matches"]}
    assert "CNIC" in types
    assert "MOBILE_PK" in types
    # CNIC (restricted) outranks mobile (internal), so that's the overall call.
    assert body["classification"] == "restricted"


def test_scan_empty_text_returns_no_matches(monkeypatch):
    response = client.post(
        "/scan", json={"text": "Nothing sensitive here."}, headers=_auth_headers(monkeypatch)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["matches"] == []
    assert body["classification"] == "public"
