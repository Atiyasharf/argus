import asyncio
from typing import List, Optional, Sequence, Tuple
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


async def scan_database(
    dsn: str,
    table: str,
    columns: Optional[Sequence[str]],
    limit: int,
    custom_patterns: Optional[Sequence[CustomPatternDef]] = None,
) -> Tuple[List[Match], int, List[str]]:
    """Single entry point api/main.py and api/tasks.py call for every DB
    scan, sync or async, regardless of engine - opens a connection
    appropriate to the DSN's scheme, scans `table` (a collection name for
    MongoDB), and always closes the connection afterward, centralizing what
    used to be a raw `asyncpg.connect(...)` + try/finally repeated at every
    call site (now Postgres-only-no-longer, so it had to move somewhere all
    five engines share).

    `UnsupportedDatabaseScheme` propagates as-is (caller-facing, not a server
    error); any other connection/scan failure is left to each caller's own
    existing generic "Could not connect" / "Scan failed" handling, exactly as
    before this module existed.
    """
    engine = engine_for_dsn(dsn)
    parsed = parse_dsn(dsn)

    if engine == "postgres":
        try:
            conn = await asyncpg.connect(dsn)
        except Exception as exc:
            raise DatabaseConnectionError(str(exc)) from exc
        try:
            return await db.scan_table(conn, table, columns, limit, custom_patterns)
        finally:
            await conn.close()

    if engine == "mysql":
        try:
            conn = await mysql_db.connect(parsed)
        except Exception as exc:
            raise DatabaseConnectionError(str(exc)) from exc
        try:
            return await mysql_db.scan_table(conn, table, columns, limit, custom_patterns)
        finally:
            conn.close()

    if engine == "mssql":
        # pytds is synchronous (see mssql_db.py's module comment) - the only
        # engine here that needs a thread handed off rather than an await.
        def _run_sync() -> Tuple[List[Match], int, List[str]]:
            try:
                conn = mssql_db.connect(parsed)
            except Exception as exc:
                raise DatabaseConnectionError(str(exc)) from exc
            try:
                return mssql_db.scan_table(conn, table, columns, limit, custom_patterns)
            finally:
                conn.close()

        return await asyncio.to_thread(_run_sync)

    if engine == "oracle":
        try:
            conn = await oracle_db.connect(parsed)
        except Exception as exc:
            raise DatabaseConnectionError(str(exc)) from exc
        try:
            return await oracle_db.scan_table(conn, table, columns, limit, custom_patterns)
        finally:
            await conn.close()

    # engine == "mongodb"
    client = mongo_db.connect(dsn)
    try:
        # Unlike every other engine here, motor's client constructor is fully
        # lazy - it never opens a socket, so there's no separate "connect"
        # step to wrap; the first real server round trip happens inside
        # scan_table itself. A genuinely bad DSN (unreachable host, bad auth,
        # no database in the URI) and a scan-time issue are therefore
        # indistinguishable from out here, so both get the same DSN-safe
        # generic treatment - an acceptable asymmetry with the SQL engines
        # since MongoDB has no free-form query text to get wrong the way a
        # malformed SQL statement would be, so there's little "helpful detail"
        # being given up by treating every failure this way.
        return await mongo_db.scan_table(client, table, columns, limit, custom_patterns)
    except Exception as exc:
        raise DatabaseConnectionError(str(exc)) from exc
    finally:
        client.close()
