import asyncio
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import SplitResult, urlsplit

import asyncpg

from . import db, mongo_db, mssql_db, mysql_db, oracle_db
from ..detectors.base import Match
from ..detectors.custom import CustomPatternDef

# Maps every scheme this project accepts in a DSN to one of five supported
# engines - several aliases per engine (postgres/postgresql, mysql/mariadb,
# mssql/sqlserver, oracle/oracledb, mongodb/mongodb+srv) since real-world DSNs
# for the same engine vary in which alias they use and there's no ambiguity
# cost to accepting both.
_ENGINE_SCHEMES = {
    "postgres": "postgres",
    "postgresql": "postgres",
    "mysql": "mysql",
    "mariadb": "mysql",
    "mssql": "mssql",
    "sqlserver": "mssql",
    "oracle": "oracle",
    "oracledb": "oracle",
    "mongodb": "mongodb",
    "mongodb+srv": "mongodb",
}

SUPPORTED_SCHEMES = sorted(_ENGINE_SCHEMES)

# Every engine module exposes the same five names (discover_tables,
# discover_text_columns/discover_text_fields, fetch_rows, scan_table) - this
# is what lets both scan_database and discover_and_scan_database below stay
# generic across all five rather than needing a branch per function per
# engine, the way an earlier version of this file did.
_ENGINE_MODULES = {
    "postgres": db,
    "mysql": mysql_db,
    "mssql": mssql_db,
    "oracle": oracle_db,
    "mongodb": mongo_db,
}

DEFAULT_MAX_TABLES = 100


class UnsupportedDatabaseScheme(ValueError):
    """Raised when a DSN's scheme doesn't match any supported engine - the
    message is shown directly to the caller (POST /scan/db and scheduled
    'db' scans both surface ValueErrors from this module as a 400)."""


class DatabaseConnectionError(Exception):
    """Raised when opening the connection itself fails, distinct from a
    failure during the scan - every caller keeps using a generic, DSN-safe
    message for this case (a raw driver exception can echo the connection
    string, which carries credentials), the same as before this dispatcher
    centralized what used to be a bare `asyncpg.connect(...)` at each call
    site. A failure *during* the scan (bad query, permissions, ...) is left
    to propagate as whatever the driver itself raised - that's caller input
    (e.g. a typo'd column) worth surfacing in detail, not a credential leak
    risk the way a raw connection exception is."""


def parse_dsn(dsn: str) -> SplitResult:
    return urlsplit(dsn)


def engine_for_dsn(dsn: str) -> str:
    scheme = parse_dsn(dsn).scheme.lower()
    try:
        return _ENGINE_SCHEMES[scheme]
    except KeyError:
        raise UnsupportedDatabaseScheme(
            f"Unsupported database DSN scheme {scheme!r} - supported: "
            + ", ".join(f"{s}://" for s in SUPPORTED_SCHEMES)
        )


async def _open_connection(engine: str, dsn: str, parsed: SplitResult) -> Any:
    """Opens a connection for `engine`, wrapping any failure in
    DatabaseConnectionError - shared by scan_database and
    discover_and_scan_database so a connect failure gets the same DSN-safe
    treatment either way. mssql_db's connect() is synchronous (see that
    module's own comment on why - no async pytds), so it alone runs via
    asyncio.to_thread rather than a bare await."""
    try:
        if engine == "postgres":
            return await asyncpg.connect(dsn)
        if engine == "mysql":
            return await mysql_db.connect(parsed)
        if engine == "mssql":
            return await asyncio.to_thread(mssql_db.connect, parsed)
        if engine == "oracle":
            return await oracle_db.connect(parsed)
        # engine == "mongodb" - motor's client constructor is fully lazy, it
        # never opens a socket (see the mongodb branch of scan_database's
        # predecessor for the fuller reasoning) - always "succeeds" here.
        return mongo_db.connect(dsn)
    except Exception as exc:
        raise DatabaseConnectionError(str(exc)) from exc


async def _close_connection(engine: str, conn: Any) -> None:
    if engine == "mssql":
        await asyncio.to_thread(conn.close)
    elif engine == "mongodb" or engine == "mysql":
        conn.close()  # both are synchronous, non-blocking calls (schedule/local cleanup only)
    else:
        await conn.close()


async def _scan_table_via_conn(
    engine: str,
    module: Any,
    conn: Any,
    table: str,
    columns: Optional[Sequence[str]],
    limit: int,
    custom_patterns: Optional[Sequence[CustomPatternDef]],
) -> Tuple[List[Match], int, List[str]]:
    if engine == "mssql":
        return await asyncio.to_thread(module.scan_table, conn, table, columns, limit, custom_patterns)
    if engine == "mongodb":
        # Unlike every other engine, motor's client constructor never opens a
        # socket (see _open_connection) - the first real server round trip
        # happens here, so a genuinely bad DSN (unreachable host, bad auth, no
        # database in the URI) and a scan-time issue are indistinguishable
        # from out here. Both get the same DSN-safe DatabaseConnectionError
        # treatment - an acceptable asymmetry with the SQL engines since
        # MongoDB has no free-form query text to get wrong the way a
        # malformed SQL statement would be, so little "helpful detail" is
        # actually being given up by treating every failure this way.
        try:
            return await module.scan_table(conn, table, columns, limit, custom_patterns)
        except Exception as exc:
            raise DatabaseConnectionError(str(exc)) from exc
    return await module.scan_table(conn, table, columns, limit, custom_patterns)


async def _discover_tables_via_conn(engine: str, module: Any, conn: Any) -> List[str]:
    if engine == "mssql":
        return await asyncio.to_thread(module.discover_tables, conn)
    if engine == "mongodb":
        # Same reasoning as _scan_table_via_conn's mongodb branch above -
        # this is often the very first real operation on the connection.
        try:
            return await module.discover_tables(conn)
        except Exception as exc:
            raise DatabaseConnectionError(str(exc)) from exc
    return await module.discover_tables(conn)


async def scan_database(
    dsn: str,
    table: str,
    columns: Optional[Sequence[str]],
    limit: int,
    custom_patterns: Optional[Sequence[CustomPatternDef]] = None,
) -> Tuple[List[Match], int, List[str]]:
    """Single entry point api/main.py and api/tasks.py call for every named-
    table DB scan, sync or async, regardless of engine - opens a connection
    appropriate to the DSN's scheme, scans `table` (a collection name for
    MongoDB), and always closes the connection afterward. See
    discover_and_scan_database below for "scan every table" instead of one
    named table.

    `UnsupportedDatabaseScheme` propagates as-is (caller-facing, not a server
    error); any other connection/scan failure is left to each caller's own
    existing generic "Could not connect" / "Scan failed" handling.
    """
    engine = engine_for_dsn(dsn)
    parsed = parse_dsn(dsn)
    module = _ENGINE_MODULES[engine]

    conn = await _open_connection(engine, dsn, parsed)
    try:
        return await _scan_table_via_conn(engine, module, conn, table, columns, limit, custom_patterns)
    finally:
        await _close_connection(engine, conn)


async def discover_and_scan_database(
    dsn: str,
    max_tables: int = DEFAULT_MAX_TABLES,
    limit: int = 1000,
    custom_patterns: Optional[Sequence[CustomPatternDef]] = None,
) -> Dict[str, Any]:
    """Enumerates every table (collection, for MongoDB) the DSN's own user
    can see and scans each in turn over one shared connection - the whole-
    database analogue of engine/connectors/s3.py's scan_prefix (list, then
    fetch+detect each item, skip a per-item failure rather than aborting the
    whole run rather than needing every table named up front the way
    scan_database above does).

    Returns {"matches": [...], "scanned_tables": [...], "skipped": [...],
    "truncated": bool} - `skipped` is a list of {"table": ..., "reason":
    ...}, same shape as scan_prefix's `skipped`. `truncated` is True when
    more tables exist than `max_tables` allowed scanning - only the first
    `max_tables` (in each engine's own discover_tables ordering) are
    scanned, the same bounded-worst-case reasoning as scan_prefix's
    `max_objects`.
    """
    engine = engine_for_dsn(dsn)
    parsed = parse_dsn(dsn)
    module = _ENGINE_MODULES[engine]

    conn = await _open_connection(engine, dsn, parsed)
    try:
        all_tables = await _discover_tables_via_conn(engine, module, conn)
        truncated = len(all_tables) > max_tables
        tables = all_tables[:max_tables]

        matches: List[Match] = []
        scanned_tables: List[str] = []
        skipped: List[Dict[str, str]] = []

        for table in tables:
            try:
                table_matches, _rows_scanned, _columns = await _scan_table_via_conn(
                    engine, module, conn, table, None, limit, custom_patterns
                )
            except Exception as exc:
                skipped.append({"table": table, "reason": str(exc)})
                continue

            scanned_tables.append(table)
            for match in table_matches:
                match.metadata = {**match.metadata, "table": table}
            matches.extend(table_matches)

        return {
            "matches": matches,
            "scanned_tables": scanned_tables,
            "skipped": skipped,
            "truncated": truncated,
        }
    finally:
        await _close_connection(engine, conn)
