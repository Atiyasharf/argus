from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_scan_defaults_to_default_policy():
    response = client.post("/scan", json={"text": "Call me on 0300-1234567 anytime."})
    assert response.status_code == 200
    body = response.json()
    assert body["policy"] == "default"
    mobile_matches = [m for m in body["matches"] if m["type"] == "MOBILE_PK"]
    assert mobile_matches[0]["sensitivity"] == "internal"
    # The digits also incidentally match the NTN pattern, but detect_all
    # suppresses it here: MOBILE_PK's High-confidence match fully contains
    # NTN's Low-confidence one, so a coincidental substring match doesn't
    # spuriously pull the phone number's classification up.
    ntn_matches = [m for m in body["matches"] if m["type"] == "NTN"]
    assert ntn_matches == []
    assert body["classification"] == "internal"


def test_scan_with_telecom_policy_elevates_mobile_number():
    response = client.post("/scan?policy=telecom", json={"text": "Call me on 0300-1234567 anytime."})
    assert response.status_code == 200
    body = response.json()
    assert body["policy"] == "telecom"
    mobile_matches = [m for m in body["matches"] if m["type"] == "MOBILE_PK"]
    assert mobile_matches[0]["sensitivity"] == "restricted"
    assert body["classification"] == "restricted"


def test_scan_with_banking_policy_elevates_ntn():
    # A bare 7-digit number with FBR/NTN context nearby.
    response = client.post("/scan?policy=banking", json={"text": "NTN on file: 1234567."})
    assert response.status_code == 200
    body = response.json()
    ntn_matches = [m for m in body["matches"] if m["type"] == "NTN"]
    assert ntn_matches[0]["sensitivity"] == "restricted"


def test_scan_rejects_unknown_policy():
    response = client.post("/scan?policy=nonexistent", json={"text": "hello"})
    assert response.status_code == 400
    assert "Unknown policy pack" in response.json()["detail"]


def test_scan_file_rejects_unknown_policy():
    response = client.post(
        "/scan/file?policy=nonexistent",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400
    assert "Unknown policy pack" in response.json()["detail"]


def test_scan_file_async_rejects_unknown_policy_before_enqueueing():
    response = client.post(
        "/scan/file/async?policy=nonexistent",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400
    assert "Unknown policy pack" in response.json()["detail"]


def test_scan_db_async_rejects_unknown_policy_before_enqueueing():
    response = client.post(
        "/scan/db/async?policy=nonexistent",
        json={"dsn": "postgresql://x", "table": "customers"},
    )
    assert response.status_code == 400
    assert "Unknown policy pack" in response.json()["detail"]


def test_scan_s3_prefix_async_rejects_unknown_policy_before_enqueueing():
    response = client.post(
        "/scan/s3/prefix/async?policy=nonexistent",
        json={"bucket": "docs"},
    )
    assert response.status_code == 400
    assert "Unknown policy pack" in response.json()["detail"]
