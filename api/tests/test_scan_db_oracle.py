import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from api.main import app
from engine.connectors import oracle_db
from engine.connectors.db_dispatch import parse_dsn

client = TestClient(app)

# Not part of docker-compose.dev.yml (unlike Postgres) - Oracle is a database
# the *user* already runs elsewhere, Argus is only ever the client. Defaults
# to a generic local address that's typically unreachable on a fresh clone,
# same skip-if-unreachable pattern as api/tests/test_scan_db.py's requires_db.
TEST_DSN = os.environ.get("TEST_ORACLE_URL", "oracle://system:password@localhost:1521/FREEPDB1")


def _db_available() -> bool:
    async def _check() -> bool:
        try:
            conn = await oracle_db.connect(parse_dsn(TEST_DSN))
        except Exception:
            return False
        await conn.close()
        return True

    return asyncio.run(_check())


requires_oracle = pytest.mark.skipif(
    not _db_available(),
    reason=f"Oracle not reachable at {TEST_DSN}; set TEST_ORACLE_URL to run this test",
)


async def _run_sql(*statements: str) -> None:
    conn = await oracle_db.connect(parse_dsn(TEST_DSN))
    try:
        cursor = conn.cursor()
        for statement in statements:
            try:
                await cursor.execute(statement)
            except Exception:
                pass
        await conn.commit()
    finally:
        await conn.close()


@requires_oracle
def test_scan_db_detects_cnic_in_oracle_table():
    asyncio.run(
        _run_sql(
            "DROP TABLE argus_test_customers",
            "CREATE TABLE argus_test_customers (id NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY, notes VARCHAR2(255))",
            "INSERT INTO argus_test_customers (notes) VALUES ('Customer CNIC is 42101-1234567-1.')",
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
        assert body["classification"] == "restricted"
    finally:
        asyncio.run(_run_sql("DROP TABLE argus_test_customers"))


@requires_oracle
def test_scan_db_auto_discovers_text_columns_in_oracle():
    asyncio.run(
        _run_sql(
            "DROP TABLE argus_test_leads",
            "CREATE TABLE argus_test_leads (id NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY, phone VARCHAR2(32))",
            "INSERT INTO argus_test_leads (phone) VALUES ('Call me on 0300-1234567 anytime.')",
        )
    )
    try:
        response = client.post("/scan/db", json={"dsn": TEST_DSN, "table": "argus_test_leads"})
        assert response.status_code == 200
        body = response.json()
        assert "PHONE" in body["columns"]
        mobile_matches = [m for m in body["matches"] if m["type"] == "MOBILE_PK"]
        assert len(mobile_matches) == 1
    finally:
        asyncio.run(_run_sql("DROP TABLE argus_test_leads"))
