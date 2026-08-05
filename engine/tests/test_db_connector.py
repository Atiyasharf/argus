import pytest

from engine.connectors import db as db_connector


@pytest.mark.parametrize("name", ["customers", "_private", "table_1", "Notes"])
def test_valid_identifiers_pass(name):
    db_connector.validate_identifier(name)  # should not raise


@pytest.mark.parametrize(
    "name",
    [
        "customers; DROP TABLE users;--",
        "table-name",
        "1table",
        "table name",
        '"table"',
        "",
    ],
)
def test_invalid_identifiers_raise(name):
    with pytest.raises(ValueError, match="Invalid identifier"):
        db_connector.validate_identifier(name)


def test_scan_rows_finds_matches_and_tags_location():
    rows = [
        {"notes": "Customer CNIC is 42101-1234567-1.", "id": 1},
        {"notes": "Nothing sensitive here.", "id": 2},
    ]
    matches = db_connector.scan_rows(rows, columns=["notes"])
    cnic_matches = [m for m in matches if m.detector == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0].metadata["column"] == "notes"
    assert cnic_matches[0].metadata["row"] == 0


def test_scan_rows_skips_none_values():
    rows = [{"notes": None}]
    assert db_connector.scan_rows(rows, columns=["notes"]) == []


def test_scan_rows_only_scans_requested_columns():
    rows = [{"notes": "CNIC: 42101-1234567-1", "internal_id": "42101-1234567-1"}]
    matches = db_connector.scan_rows(rows, columns=["notes"])
    assert all(m.metadata["column"] == "notes" for m in matches)
