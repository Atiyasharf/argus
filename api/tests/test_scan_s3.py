from fastapi.testclient import TestClient

from api.main import app
from engine.connectors import s3 as s3_connector

client = TestClient(app)


def test_scan_s3_detects_cnic(monkeypatch):
    monkeypatch.setattr(
        s3_connector,
        "fetch_object_text",
        lambda bucket, key, **kwargs: "My CNIC is 42101-1234567-1.",
    )

    response = client.post("/scan/s3", json={"bucket": "docs", "key": "notes.txt"})
    assert response.status_code == 200
    body = response.json()
    assert body["bucket"] == "docs"
    assert body["key"] == "notes.txt"
    cnic_matches = [m for m in body["matches"] if m["type"] == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0]["sensitivity"] == "restricted"
    assert body["classification"] == "restricted"


def test_scan_s3_missing_object_returns_400(monkeypatch):
    def _raise(bucket, key, **kwargs):
        raise ValueError(f"Could not access s3://{bucket}/{key}: NoSuchKey")

    monkeypatch.setattr(s3_connector, "fetch_object_text", _raise)

    response = client.post("/scan/s3", json={"bucket": "docs", "key": "missing.txt"})
    assert response.status_code == 400
    assert "Could not access" in response.json()["detail"]


def test_scan_s3_clean_object_is_public(monkeypatch):
    monkeypatch.setattr(s3_connector, "fetch_object_text", lambda bucket, key, **kwargs: "Nothing sensitive here.")

    response = client.post("/scan/s3", json={"bucket": "docs", "key": "clean.txt"})
    assert response.status_code == 200
    body = response.json()
    assert body["matches"] == []
    assert body["classification"] == "public"
