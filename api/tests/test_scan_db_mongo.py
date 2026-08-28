import os

import pymongo
import pytest
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)

# Not part of docker-compose.dev.yml (unlike Postgres) - MongoDB is a database
# the *user* already runs elsewhere, Argus is only ever the client. Defaults
# to a generic local address that's typically unreachable on a fresh clone,
# same skip-if-unreachable pattern as api/tests/test_scan_db.py's requires_db.
TEST_DSN = os.environ.get("TEST_MONGO_URL", "mongodb://localhost:27017/argus_test")

# Plain pymongo (synchronous) for test setup/teardown - motor (what
# engine/connectors/mongo_db.py and the real /scan/db path use) is fully
# async, and there's no reason to fight an event loop just to seed a
# collection before the test's actual subject (the real HTTP call below)
# exercises the async path for real.
_sync_client = pymongo.MongoClient(TEST_DSN, serverSelectionTimeoutMS=2000)


def _db_available() -> bool:
    try:
        _sync_client.admin.command("ping")
    except Exception:
        return False
    return True


requires_mongo = pytest.mark.skipif(
    not _db_available(),
    reason=f"MongoDB not reachable at {TEST_DSN}; set TEST_MONGO_URL to run this test",
)


@requires_mongo
def test_scan_db_detects_cnic_in_mongo_collection():
    db = _sync_client.get_default_database()
    db.argus_test_customers.drop()
    db.argus_test_customers.insert_one({"notes": "Customer CNIC is 42101-1234567-1."})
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
        db.argus_test_customers.drop()


@requires_mongo
def test_scan_db_auto_discovers_text_fields_in_mongo():
    db = _sync_client.get_default_database()
    db.argus_test_leads.drop()
    db.argus_test_leads.insert_one({"phone": "Call me on 0300-1234567 anytime."})
    try:
        response = client.post("/scan/db", json={"dsn": TEST_DSN, "table": "argus_test_leads"})
        assert response.status_code == 200
        body = response.json()
        assert "phone" in body["columns"]
        mobile_matches = [m for m in body["matches"] if m["type"] == "MOBILE_PK"]
        assert len(mobile_matches) == 1
    finally:
        db.argus_test_leads.drop()
