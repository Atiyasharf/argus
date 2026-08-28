from typing import Any, Dict, List, Optional, Sequence, Tuple

from motor.motor_asyncio import AsyncIOMotorClient

from .db import scan_rows, validate_identifier
from ..detectors.base import Match
from ..detectors.custom import CustomPatternDef

# MongoDB is schemaless - there's no information_schema/USER_TAB_COLUMNS
# equivalent to ask "what text columns does this table have." Discovery here
# means sampling documents and noting which top-level field names hold a
# string value in at least one sampled document, the closest analogue to the
# other engines' "text-typed column" discovery.
_DISCOVERY_SAMPLE_SIZE = 100

# Every document has this field and it's never itself sensitive free text (an
# opaque generated identifier) - excluded from auto-discovery the same way a
# SQL table's own serial/auto-increment primary key wouldn't be selected as a
# "text column" to scan. Still scannable if a caller explicitly names it in
# `columns`.
_EXCLUDED_FIELDS = {"_id"}


def connect(dsn: str) -> "AsyncIOMotorClient":
    """Unlike every other engine here, motor takes the DSN string directly
    (a real `mongodb://` or `mongodb+srv://` URI) rather than needing it
    parsed into components first."""
    return AsyncIOMotorClient(dsn, serverSelectionTimeoutMS=5000)


async def discover_tables(conn: "AsyncIOMotorClient") -> List[str]:
    """Named `discover_tables`, not `discover_collections`, to match every
    other engine module's signature (same reasoning as scan_table's own
    `table` parameter above) - lets db_dispatch.py's whole-database
    discovery loop call this generically across all five engines."""
    db = conn.get_default_database()
    return sorted(await db.list_collection_names())


async def discover_text_fields(conn: "AsyncIOMotorClient", collection: str) -> List[str]:
    validate_identifier(collection)
    db = conn.get_default_database()
    fields: List[str] = []
    seen = set(_EXCLUDED_FIELDS)
    cursor = db[collection].find().limit(_DISCOVERY_SAMPLE_SIZE)
    async for document in cursor:
        for key, value in document.items():
            if key in seen:
                continue
            if isinstance(value, str):
                fields.append(key)
                seen.add(key)
    return fields


async def fetch_rows(conn: "AsyncIOMotorClient", collection: str, columns: Sequence[str], limit: int) -> List[Dict[str, Any]]:
    validate_identifier(collection)
    db = conn.get_default_database()
    projection = {c: 1 for c in columns}
    projection["_id"] = 0
    cursor = db[collection].find({}, projection).limit(limit)
    return [document async for document in cursor]


async def scan_table(
    conn: "AsyncIOMotorClient",
    table: str,
    columns: Optional[Sequence[str]] = None,
    limit: int = 1000,
    custom_patterns: Optional[Sequence[CustomPatternDef]] = None,
) -> Tuple[List[Match], int, List[str]]:
    """`table` is a MongoDB collection name here - kept as `table` to match
    every other engine's scan_table signature, so engine/connectors/db_dispatch.py
    doesn't need engine-specific parameter names."""
    validate_identifier(table)
    resolved_columns = list(columns) if columns else await discover_text_fields(conn, table)
    if not resolved_columns:
        return [], 0, []
    # Documents are already Mapping[str, Any] - no row-shape translation
    # needed before handing them to the same scan_rows every SQL engine uses.
    rows = await fetch_rows(conn, table, resolved_columns, limit)
    return scan_rows(rows, resolved_columns, custom_patterns), len(rows), resolved_columns
