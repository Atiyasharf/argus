import io

import openpyxl
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def _xlsx_bytes(rows: list) -> bytes:
    workbook = openpyxl.Workbook()
    ws = workbook.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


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


def test_scan_file_detects_matches_in_xlsx():
    xlsx_bytes = _xlsx_bytes([["name", "cnic"], ["Ali Raza", "42101-1234567-1"]])
    response = client.post(
        "/scan/file",
        files={
            "file": (
                "customers.xlsx",
                io.BytesIO(xlsx_bytes),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert response.status_code == 200
    body = response.json()
    types = {m["type"] for m in body["matches"]}
    assert "CNIC" in types
    assert body["classification"] == "restricted"


def test_scan_file_rejects_unsupported_extension():
    # .doc (legacy pre-2007 Word) is deliberately not supported - see the
    # SUPPORTED_EXTENSIONS comment in engine/connectors/file.py for why.
    response = client.post(
        "/scan/file",
        files={"file": ("report.doc", io.BytesIO(b"legacy word doc bytes"), "application/msword")},
    )
    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]
