from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote

import pytds

from .db import scan_rows, validate_identifier
from ..detectors.base import Match
from ..detectors.custom import CustomPatternDef

TEXT_COLUMN_TYPES = ("char", "varchar", "nchar", "nvarchar", "text", "ntext")

# python-tds (pytds) is a pure-Python, synchronous TDS implementation - MIT
# licensed and needs no ODBC driver install, unlike pyodbc/aioodbc which would
# need Microsoft's proprietary ODBC Driver for SQL Server (its own separate
# EULA) baked into the api image. Every function in this module is therefore
# plain blocking I/O - engine/connectors/db_dispatch.py runs the whole thing
# via asyncio.to_thread rather than awaiting it directly, the same way
# api/connectors/file.py's PNG/OCR path is CPU/IO-bound sync code called from
# an async context.


def connect(parsed) -> "pytds.Connection":
    """`parsed` is a urllib.parse.SplitResult from a `mssql://user:pass@host:port/db` DSN."""
    return pytds.connect(
        dsn=parsed.hostname or "localhost",
        port=parsed.port or 1433,
        user=unquote(parsed.username) if parsed.username else None,
        password=unquote(parsed.password) if parsed.password else None,
        database=parsed.path.lstrip("/") or None,
        as_dict=True,
    )


def discover_tables(conn: "pytds.Connection") -> List[str]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_TYPE = 'BASE TABLE' ORDER BY TABLE_NAME"
        )
        rows = cur.fetchall()
    return [row["TABLE_NAME"] for row in rows]


def discover_text_columns(conn: "pytds.Connection", table: str) -> List[str]:
    validate_identifier(table)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_NAME = %s AND DATA_TYPE IN "
            f"({', '.join(['%s'] * len(TEXT_COLUMN_TYPES))}) "
            "ORDER BY ORDINAL_POSITION",
            (table, *TEXT_COLUMN_TYPES),
        )
        rows = cur.fetchall()
    return [row["COLUMN_NAME"] for row in rows]


def fetch_rows(conn: "pytds.Connection", table: str, columns: Sequence[str], limit: int) -> List[Dict[str, Any]]:
    validate_identifier(table)
    for column in columns:
        validate_identifier(column)
    column_list = ", ".join(f"[{c}]" for c in columns)
    # TOP doesn't take a bound parameter the way LIMIT does on the other
    # engines - `limit` is always a validated int from the request model
    # (never attacker-controlled text), so direct interpolation here carries
    # no injection risk, same reasoning already applied to Oracle's FETCH
    # FIRST clause below.
    query = f"SELECT TOP {int(limit)} {column_list} FROM [{table}]"
    with conn.cursor() as cur:
        cur.execute(query)
        return list(cur.fetchall())


def scan_table(
    conn: "pytds.Connection",
    table: str,
    columns: Optional[Sequence[str]] = None,
    limit: int = 1000,
    custom_patterns: Optional[Sequence[CustomPatternDef]] = None,
) -> Tuple[List[Match], int, List[str]]:
    validate_identifier(table)
    resolved_columns = list(columns) if columns else discover_text_columns(conn, table)
    if not resolved_columns:
        return [], 0, []
    rows = fetch_rows(conn, table, resolved_columns, limit)
    return scan_rows(rows, resolved_columns, custom_patterns), len(rows), resolved_columns
