from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote

import aiomysql

from .db import scan_rows, validate_identifier
from ..detectors.base import Match
from ..detectors.custom import CustomPatternDef

TEXT_COLUMN_TYPES = ("char", "varchar", "text", "tinytext", "mediumtext", "longtext")


async def connect(parsed) -> "aiomysql.Connection":
    """`parsed` is a urllib.parse.SplitResult from a `mysql://user:pass@host:port/db`
    DSN (see engine/connectors/db.py's parse_dsn) - aiomysql takes connection
    kwargs, not a URL, unlike asyncpg/motor which accept a DSN string directly."""
    return await aiomysql.connect(
        host=parsed.hostname or "localhost",
        port=parsed.port or 3306,
        user=unquote(parsed.username) if parsed.username else None,
        password=unquote(parsed.password) if parsed.password else None,
        db=parsed.path.lstrip("/") or None,
    )


async def discover_tables(conn: "aiomysql.Connection") -> List[str]:
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' "
            "ORDER BY table_name"
        )
        rows = await cur.fetchall()
    return [row[0] for row in rows]


async def discover_text_columns(conn: "aiomysql.Connection", table: str) -> List[str]:
    validate_identifier(table)
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = %s AND table_schema = DATABASE() AND data_type IN "
            f"({', '.join(['%s'] * len(TEXT_COLUMN_TYPES))}) "
            "ORDER BY ordinal_position",
            (table, *TEXT_COLUMN_TYPES),
        )
        rows = await cur.fetchall()
    return [row[0] for row in rows]


async def fetch_rows(conn: "aiomysql.Connection", table: str, columns: Sequence[str], limit: int) -> List[Dict[str, Any]]:
    validate_identifier(table)
    for column in columns:
        validate_identifier(column)
    column_list = ", ".join(f"`{c}`" for c in columns)
    query = f"SELECT {column_list} FROM `{table}` LIMIT %s"
    async with conn.cursor(aiomysql.DictCursor) as cur:
        await cur.execute(query, (limit,))
        return list(await cur.fetchall())


async def scan_table(
    conn: "aiomysql.Connection",
    table: str,
    columns: Optional[Sequence[str]] = None,
    limit: int = 1000,
    custom_patterns: Optional[Sequence[CustomPatternDef]] = None,
) -> Tuple[List[Match], int, List[str]]:
    validate_identifier(table)
    resolved_columns = list(columns) if columns else await discover_text_columns(conn, table)
    if not resolved_columns:
        return [], 0, []
    rows = await fetch_rows(conn, table, resolved_columns, limit)
    return scan_rows(rows, resolved_columns, custom_patterns), len(rows), resolved_columns
