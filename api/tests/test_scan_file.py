import io

from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_scan_file_detects_cnic_in_txt():
    response = client.post(
        "/scan/file",
        files={"file": ("notes.txt", io.BytesIO(b"My CNIC is 42101-1234567-1."), "text/plain")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "notes.txt"
    cnic_matches = [m for m in body["matches"] if m["type"] == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0]["confidence"] == "high"
    assert cnic_matches[0]["sensitivity"] == "restricted"
    assert body["classification"] == "restricted"


def test_scan_file_detects_matches_in_csv():
    csv_bytes = b"name,cnic\nAli Raza,42101-1234567-1\n"
    response = client.post(
        "/scan/file",
        files={"file": ("customers.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    types = {m["type"] for m in body["matches"]}
    assert "CNIC" in types
    assert body["classification"] == "restricted"


def test_scan_file_rejects_unsupported_extension():
    response = client.post(
        "/scan/file",
        files={"file": ("report.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
    )
    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]
