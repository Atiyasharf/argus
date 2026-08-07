import asyncio
import os

import asyncpg
import pytest
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)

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


async def _run_sql(*statements: str, params: list = None) -> None:
    conn = await asyncpg.connect(TEST_DSN)
    try:
        for i, statement in enumerate(statements):
            args = params[i] if params and i < len(params) else []
            await conn.execute(statement, *args)
    finally:
        await conn.close()


@requires_db
def test_scan_db_detects_cnic_in_table():
    asyncio.run(
        _run_sql(
            "DROP TABLE IF EXISTS argus_test_customers",
            "CREATE TABLE argus_test_customers (id serial primary key, notes text)",
            "INSERT INTO argus_test_customers (notes) VALUES ($1)",
            params=[[], [], ["Customer CNIC is 42101-1234567-1."]],
        )
    )
    try:
        response = client.post(
            "/scan/db",
            json={"dsn": TEST_DSN, "table": "argus_test_customers", "columns": ["notes"]},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["rows_scanned"] == 1
        cnic_matches = [m for m in body["matches"] if m["type"] == "CNIC"]
        assert len(cnic_matches) == 1
        assert cnic_matches[0]["confidence"] == "high"
        assert cnic_matches[0]["column"] == "notes"
        assert cnic_matches[0]["row"] == 0
        assert cnic_matches[0]["sensitivity"] == "restricted"
        assert body["classification"] == "restricted"
    finally:
        asyncio.run(_run_sql("DROP TABLE IF EXISTS argus_test_customers"))


@requires_db
def test_scan_db_auto_discovers_text_columns():
    asyncio.run(
        _run_sql(
            "DROP TABLE IF EXISTS argus_test_leads",
            "CREATE TABLE argus_test_leads (id serial primary key, phone varchar(32))",
            "INSERT INTO argus_test_leads (phone) VALUES ($1)",
            params=[[], [], ["Call me on 0300-1234567 anytime."]],
        )
    )
    try:
        response = client.post("/scan/db", json={"dsn": TEST_DSN, "table": "argus_test_leads"})
        assert response.status_code == 200
        body = response.json()
        assert "phone" in body["columns"]
        mobile_matches = [m for m in body["matches"] if m["type"] == "MOBILE_PK"]
        assert len(mobile_matches) == 1
        assert mobile_matches[0]["sensitivity"] == "internal"
        # The digits also incidentally match the NTN pattern, but detect_all
        # suppresses it: MOBILE_PK's High-confidence match fully contains
        # NTN's Low-confidence one.
        ntn_matches = [m for m in body["matches"] if m["type"] == "NTN"]
        assert ntn_matches == []
        assert body["classification"] == "internal"
    finally:
        asyncio.run(_run_sql("DROP TABLE IF EXISTS argus_test_leads"))


def test_scan_db_rejects_invalid_table_identifier():
    response = client.post(
        "/scan/db",
        json={"dsn": TEST_DSN, "table": "customers; DROP TABLE users;--"},
    )
    assert response.status_code == 400
    assert "Invalid identifier" in response.json()["detail"]
