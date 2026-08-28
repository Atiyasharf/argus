from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote

import oracledb

from .db import scan_rows, validate_identifier
from ..detectors.base import Match
from ..detectors.custom import CustomPatternDef

TEXT_COLUMN_TYPES = ("VARCHAR2", "CHAR", "CLOB", "NCLOB", "NVARCHAR2", "LONG")


async def connect(parsed) -> "oracledb.AsyncConnection":
    """`parsed` is a urllib.parse.SplitResult from an `oracle://user:pass@host:port/service_name`
    DSN. Thin mode (the default - no `oracledb.init_oracle_client()` call
    anywhere in this codebase) needs no Oracle Instant Client install, unlike
    the older cx_Oracle/thick-mode path - keeps this self-contained the same
    way asyncpg/aiomysql/motor already are, with nothing proprietary baked
    into the api image."""
    return await oracledb.connect_async(
        user=unquote(parsed.username) if parsed.username else None,
        password=unquote(parsed.password) if parsed.password else None,
        host=parsed.hostname or "localhost",
        port=parsed.port or 1521,
        service_name=parsed.path.lstrip("/") or None,
    )


def _rows_as_dicts(cursor, rows: List[Tuple]) -> List[Dict[str, Any]]:
    columns = [d[0] for d in cursor.description]
    return [dict(zip(columns, row)) for row in rows]


async def discover_tables(conn: "oracledb.AsyncConnection") -> List[str]:
    # USER_TABLES (not ALL_TABLES) - same "connecting user's own tables only"
    # scoping as discover_text_columns's USER_TAB_COLUMNS below.
    cursor = conn.cursor()
    await cursor.execute("SELECT table_name FROM user_tables ORDER BY table_name")
    rows = await cursor.fetchall()
    return [row[0] for row in rows]


async def discover_text_columns(conn: "oracledb.AsyncConnection", table: str) -> List[str]:
    validate_identifier(table)
    cursor = conn.cursor()
    # USER_TAB_COLUMNS (not ALL_TAB_COLUMNS) - columns owned by the DSN's own
    # connecting user, matching how a scan DSN always targets that user's own
    # tables on every other engine here (no cross-schema browsing).
    await cursor.execute(
        "SELECT column_name FROM user_tab_columns "
        "WHERE table_name = :table_name AND data_type IN "
        f"({', '.join(f':t{i}' for i in range(len(TEXT_COLUMN_TYPES)))}) "
        "ORDER BY column_id",
        {"table_name": table.upper(), **{f"t{i}": t for i, t in enumerate(TEXT_COLUMN_TYPES)}},
    )
    rows = await cursor.fetchall()
    return [row[0] for row in rows]


async def fetch_rows(conn: "oracledb.AsyncConnection", table: str, columns: Sequence[str], limit: int) -> List[Dict[str, Any]]:
    """`columns` must already be uppercased (see scan_table) - Oracle's
    result-set metadata (`cursor.description`, what `_rows_as_dicts` keys
    every row by) always reports an unquoted column's name uppercased
    regardless of how the SELECT list itself was cased, so passing a
    lowercase `columns` through unchanged would make every row dict keyed
    differently than the caller expects."""
    validate_identifier(table)
    for column in columns:
        validate_identifier(column)
    # Deliberately NOT double-quoted, unlike every other engine here - Oracle
    # folds an *unquoted* identifier to uppercase (both at CREATE TABLE time
    # and here), matching how discover_text_columns above already looks
    # tables up via USER_TAB_COLUMNS (which stores names uppercased). A
    # double-quoted "table" would instead be taken completely literally,
    # case and all - a real bug caught in testing: a table created the normal
    # (unquoted) way as `customers` is actually stored as `CUSTOMERS`, so
    # `SELECT ... FROM "customers"` raised ORA-00942 (table does not exist)
    # even though the table was right there. validate_identifier already
    # restricts every name here to [A-Za-z_][A-Za-z0-9_]* before it ever
    # reaches this f-string, so leaving it unquoted carries no injection risk.
    column_list = ", ".join(columns)
    # `limit` is always a validated int from the request model, never
    # attacker-controlled text - direct interpolation here carries no
    # injection risk, same reasoning as mssql_db.py's TOP clause.
    query = f"SELECT {column_list} FROM {table} FETCH FIRST {int(limit)} ROWS ONLY"
    cursor = conn.cursor()
    await cursor.execute(query)
    rows = await cursor.fetchall()
    return _rows_as_dicts(cursor, rows)


async def scan_table(
    conn: "oracledb.AsyncConnection",
    table: str,
    columns: Optional[Sequence[str]] = None,
    limit: int = 1000,
    custom_patterns: Optional[Sequence[CustomPatternDef]] = None,
) -> Tuple[List[Match], int, List[str]]:
    validate_identifier(table)
    if columns:
        # Uppercased before anything else touches them - real bug caught in
        # testing: an explicit `columns=["notes"]` (the natural lowercase
        # shape every other engine's request body uses) queried fine, but
        # every match was silently dropped, because the returned row dicts
        # were keyed "NOTES" (Oracle's result-set metadata always reports an
        # unquoted column name uppercased) while scan_rows was looking each
        # value up by the caller's original lowercase "notes" - a case
        # mismatch, not a missing value. discover_text_columns's own output
        # was never affected (USER_TAB_COLUMNS already reports uppercase),
        # which is why only the explicit-columns path showed this bug.
        resolved_columns = [c.upper() for c in columns]
    else:
        resolved_columns = await discover_text_columns(conn, table)
    if not resolved_columns:
        return [], 0, []
    rows = await fetch_rows(conn, table, resolved_columns, limit)
    return scan_rows(rows, resolved_columns, custom_patterns), len(rows), resolved_columns
