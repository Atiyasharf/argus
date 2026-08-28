import os

import pytest
from fastapi.testclient import TestClient

from api.main import app
from engine.connectors import mssql_db
from engine.connectors.db_dispatch import parse_dsn

client = TestClient(app)

# Not part of docker-compose.dev.yml (unlike Postgres) - SQL Server is a
# database the *user* already runs elsewhere, Argus is only ever the client.
# Defaults to a generic local address that's typically unreachable on a fresh
# clone, same skip-if-unreachable pattern as api/tests/test_scan_db.py's
# requires_db.
TEST_DSN = os.environ.get("TEST_MSSQL_URL", "mssql://sa:password@localhost:1433/argus_test")


def _db_available() -> bool:
    try:
        conn = mssql_db.connect(parse_dsn(TEST_DSN))
    except Exception:
        return False
    conn.close()
    return True


requires_mssql = pytest.mark.skipif(
    not _db_available(),
    reason=f"SQL Server not reachable at {TEST_DSN}; set TEST_MSSQL_URL to run this test",
)


def _run_sql(*statements: str) -> None:
    parsed = parse_dsn(TEST_DSN)
    conn = mssql_db.connect(parsed)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            for statement in statements:
                cur.execute(statement)
    finally:
        conn.close()


@requires_mssql
def test_scan_db_detects_cnic_in_mssql_table():
    _run_sql(
        "IF OBJECT_ID('argus_test_customers') IS NOT NULL DROP TABLE argus_test_customers",
        "CREATE TABLE argus_test_customers (id INT IDENTITY PRIMARY KEY, notes VARCHAR(255))",
        "INSERT INTO argus_test_customers (notes) VALUES ('Customer CNIC is 42101-1234567-1.')",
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
        assert body["classification"] == "restricted"
    finally:
        _run_sql("IF OBJECT_ID('argus_test_customers') IS NOT NULL DROP TABLE argus_test_customers")


@requires_mssql
def test_scan_db_auto_discovers_text_columns_in_mssql():
    _run_sql(
        "IF OBJECT_ID('argus_test_leads') IS NOT NULL DROP TABLE argus_test_leads",
        "CREATE TABLE argus_test_leads (id INT IDENTITY PRIMARY KEY, phone VARCHAR(32))",
        "INSERT INTO argus_test_leads (phone) VALUES ('Call me on 0300-1234567 anytime.')",
    )
    try:
        response = client.post("/scan/db", json={"dsn": TEST_DSN, "table": "argus_test_leads"})
        assert response.status_code == 200
        body = response.json()
        assert "phone" in body["columns"]
        mobile_matches = [m for m in body["matches"] if m["type"] == "MOBILE_PK"]
        assert len(mobile_matches) == 1
    finally:
        _run_sql("IF OBJECT_ID('argus_test_leads') IS NOT NULL DROP TABLE argus_test_leads")
