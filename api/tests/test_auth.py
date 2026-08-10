from fastapi.testclient import TestClient

from api import config
from api.main import app

client = TestClient(app)


def test_no_api_key_configured_means_no_auth_required(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", None)
    response = client.post("/scan", json={"text": "hello"})
    assert response.status_code == 200


def test_missing_header_is_rejected_when_api_key_configured(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    response = client.post("/scan", json={"text": "hello"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Missing or invalid API key"


def test_wrong_key_is_rejected(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    response = client.post("/scan", json={"text": "hello"}, headers={"X-API-Key": "wrong"})
    assert response.status_code == 401


def test_correct_key_is_accepted(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    response = client.post("/scan", json={"text": "hello"}, headers={"X-API-Key": "secret-123"})
    assert response.status_code == 200


def test_health_never_requires_a_key(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    response = client.get("/health")
    assert response.status_code == 200


def test_get_endpoints_are_also_gated(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    response = client.get("/scans")
    assert response.status_code == 401


def test_delete_endpoint_is_also_gated(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "secret-123")
    response = client.delete("/scans/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 401
