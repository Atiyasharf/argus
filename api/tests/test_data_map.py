import asyncio
import uuid

from api import history
from api.tests.test_history import requires_db


def _record(scan_type, classification, matches, source, **kwargs):
    scan_id = str(uuid.uuid4())
    asyncio.run(history.record_scan(scan_id, scan_type, "sync", "default", classification, matches, source=source, **kwargs))
    return scan_id


@requires_db
def test_data_map_includes_a_file_source():
    scan_id = _record(
        "file",
        "restricted",
        [{"type": "CNIC", "start": 0, "end": 16, "confidence": "high", "sensitivity": "restricted"}],
        {"filename": "argus_data_map_test_unique_file.xlsx"},
    )
    try:
        rows = asyncio.run(history.data_map(limit=500))
        matching = [r for r in rows if r["source_key"] == "argus_data_map_test_unique_file.xlsx"]
        assert len(matching) == 1
        assert matching[0]["source_kind"] == "file"
        assert matching[0]["classification"] == "restricted"
        assert matching[0]["latest_scan_id"] == scan_id
        assert matching[0]["scan_count"] == 1
    finally:
        asyncio.run(history.delete_scan(scan_id))


@requires_db
def test_data_map_excludes_public_only_sources():
    scan_id = _record("file", "public", [], {"filename": "argus_data_map_test_clean_file.txt"})
    try:
        rows = asyncio.run(history.data_map(limit=500))
        assert not any(r["source_key"] == "argus_data_map_test_clean_file.txt" for r in rows)
    finally:
        asyncio.run(history.delete_scan(scan_id))


@requires_db
def test_data_map_merges_db_and_db_discover_scans_of_the_same_table():
    table_name = f"argus_data_map_test_table_{uuid.uuid4().hex[:8]}"
    scan_id_1 = _record(
        "db",
        "internal",
        [{"type": "EMAIL", "start": 0, "end": 5, "confidence": "medium", "sensitivity": "internal", "column": "notes", "row": 0}],
        {"table": table_name, "columns": ["notes"], "rows_scanned": 1},
    )
    scan_id_2 = _record(
        "db_discover",
        "restricted",
        [
            {
                "type": "CNIC",
                "start": 0,
                "end": 16,
                "confidence": "high",
                "sensitivity": "restricted",
                "table": table_name,
                "column": "notes",
                "row": 0,
            }
        ],
        {"max_tables": 100, "scanned_tables": [table_name], "skipped": [], "truncated": False},
    )
    try:
        rows = asyncio.run(history.data_map(limit=500))
        matching = [r for r in rows if r["source_kind"] == "db_table" and r["source_key"] == table_name]
        assert len(matching) == 1
        # Highest tier across both scans, not just the most recent one.
        assert matching[0]["classification"] == "restricted"
        assert matching[0]["scan_count"] == 2
        assert matching[0]["latest_scan_id"] == scan_id_2
    finally:
        asyncio.run(history.delete_scan(scan_id_1))
        asyncio.run(history.delete_scan(scan_id_2))


@requires_db
def test_data_map_unnests_folder_matches_per_file():
    root_tag = uuid.uuid4().hex[:8]
    scan_id = _record(
        "folder",
        "restricted",
        [
            {
                "type": "CNIC",
                "start": 0,
                "end": 16,
                "confidence": "high",
                "sensitivity": "restricted",
                "path": f"argus_data_map_test_{root_tag}/customers/a.txt",
            },
            {
                "type": "MOBILE_PK",
                "start": 0,
                "end": 12,
                "confidence": "medium",
                "sensitivity": "internal",
                "path": f"argus_data_map_test_{root_tag}/customers/b.txt",
            },
        ],
        {"path": "customers", "scanned_paths": ["customers/a.txt", "customers/b.txt"], "skipped": [], "truncated": False},
    )
    try:
        rows = asyncio.run(history.data_map(limit=500))
        by_key = {r["source_key"]: r for r in rows if r["source_kind"] == "folder_file" and root_tag in r["source_key"]}
        assert by_key[f"argus_data_map_test_{root_tag}/customers/a.txt"]["classification"] == "restricted"
        assert by_key[f"argus_data_map_test_{root_tag}/customers/b.txt"]["classification"] == "internal"
    finally:
        asyncio.run(history.delete_scan(scan_id))


@requires_db
def test_data_map_unnests_folder_upload_matches_per_file_under_file_kind():
    # folder_upload deliberately shares 'file's source_kind, not 'folder_file's -
    # see the comment above _DATA_MAP_SQL in api/history.py for why.
    root_tag = uuid.uuid4().hex[:8]
    scan_id = _record(
        "folder_upload",
        "restricted",
        [
            {
                "type": "CNIC",
                "start": 0,
                "end": 16,
                "confidence": "high",
                "sensitivity": "restricted",
                "path": f"argus_data_map_test_{root_tag}/customers/a.txt",
            },
        ],
        {"scanned_paths": [f"argus_data_map_test_{root_tag}/customers/a.txt"], "skipped": [], "truncated": False},
    )
    try:
        rows = asyncio.run(history.data_map(limit=500))
        matching = [
            r for r in rows if r["source_kind"] == "file" and r["source_key"] == f"argus_data_map_test_{root_tag}/customers/a.txt"
        ]
        assert len(matching) == 1
        assert matching[0]["classification"] == "restricted"
    finally:
        asyncio.run(history.delete_scan(scan_id))


@requires_db
def test_data_map_unnests_archive_matches_per_member_under_file_kind():
    # archive shares 'file's source_kind for the same reason folder_upload
    # does - see the comment above _DATA_MAP_SQL in api/history.py.
    root_tag = uuid.uuid4().hex[:8]
    scan_id = _record(
        "archive",
        "restricted",
        [
            {
                "type": "CNIC",
                "start": 0,
                "end": 16,
                "confidence": "high",
                "sensitivity": "restricted",
                "path": f"argus_data_map_test_{root_tag}/customers/a.txt",
            },
        ],
        {"filename": "bundle.zip", "scanned_paths": [f"argus_data_map_test_{root_tag}/customers/a.txt"], "skipped": [], "truncated": False},
    )
    try:
        rows = asyncio.run(history.data_map(limit=500))
        matching = [
            r for r in rows if r["source_kind"] == "file" and r["source_key"] == f"argus_data_map_test_{root_tag}/customers/a.txt"
        ]
        assert len(matching) == 1
        assert matching[0]["classification"] == "restricted"
    finally:
        asyncio.run(history.delete_scan(scan_id))


@requires_db
def test_data_map_unnests_s3_prefix_matches_per_object():
    bucket = f"argus-data-map-test-{uuid.uuid4().hex[:8]}"
    scan_id = _record(
        "s3_prefix",
        "restricted",
        [
            {
                "type": "CNIC",
                "start": 0,
                "end": 16,
                "confidence": "high",
                "sensitivity": "restricted",
                "key": "customers/a.txt",
            },
            {
                "type": "MOBILE_PK",
                "start": 0,
                "end": 12,
                "confidence": "medium",
                "sensitivity": "internal",
                "key": "customers/b.txt",
            },
        ],
        {"bucket": bucket, "prefix": "customers/", "scanned_keys": ["customers/a.txt", "customers/b.txt"], "skipped": [], "truncated": False},
    )
    try:
        rows = asyncio.run(history.data_map(limit=500))
        by_key = {r["source_key"]: r for r in rows if r["source_kind"] == "s3_object" and r["source_key"].startswith(bucket)}
        assert by_key[f"{bucket}/customers/a.txt"]["classification"] == "restricted"
        assert by_key[f"{bucket}/customers/b.txt"]["classification"] == "internal"
    finally:
        asyncio.run(history.delete_scan(scan_id))
