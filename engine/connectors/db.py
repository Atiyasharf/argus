import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ..detectors import detect_all
from ..detectors.base import Match
from ..detectors.custom import CustomPatternDef

IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

TEXT_COLUMN_TYPES = ("text", "character varying", "character")


def validate_identifier(name: str) -> None:
    """Guard against SQL injection via table/column names, which asyncpg can't parameterize."""
    if not IDENTIFIER_RE.match(name):
        raise ValueError(f"Invalid identifier: {name!r}")


def scan_rows(
    rows: Sequence[Mapping[str, Any]],
    columns: Sequence[str],
    custom_patterns: Optional[Sequence[CustomPatternDef]] = None,
) -> List[Match]:
    """Pure scanning logic over already-fetched rows, independent of asyncpg for easy testing."""
    matches: List[Match] = []
    for row_index, row in enumerate(rows):
        for column in columns:
            value = row.get(column)
            if value is None:
                continue
            for match in detect_all(str(value), custom_patterns=custom_patterns):
                match.metadata = {**match.metadata, "column": column, "row": row_index}
                matches.append(match)
    return matches


async def discover_tables(conn: Any) -> List[str]:
    """Every ordinary (non-view) table visible to the DSN's own user in the
    `public` schema - the "what tables even exist" half of whole-database
    discovery, one level up from discover_text_columns's "what columns does
    *this* table have." `public` rather than every schema: matches how a
    typical Postgres DSN's default search_path works, and keeps this
    symmetric with every other engine here scoping discovery to the
    connecting user's own default schema/database (Oracle's USER_TABLES,
    MySQL/MSSQL's DATABASE()-scoped information_schema query)."""
    rows = await conn.fetch(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
        "ORDER BY table_name"
    )
    return [row["table_name"] for row in rows]


async def discover_text_columns(conn: Any, table: str) -> List[str]:
    validate_identifier(table)
    rows = await conn.fetch(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = $1 AND data_type = ANY($2::text[]) "
        "ORDER BY ordinal_position",
        table,
        list(TEXT_COLUMN_TYPES),
    )
    return [row["column_name"] for row in rows]


async def fetch_rows(conn: Any, table: str, columns: Sequence[str], limit: int) -> List[Dict[str, Any]]:
    validate_identifier(table)
    for column in columns:
        validate_identifier(column)
    column_list = ", ".join(f'"{c}"' for c in columns)
    query = f'SELECT {column_list} FROM "{table}" LIMIT $1'
    records = await conn.fetch(query, limit)
    return [dict(record) for record in records]


async def scan_table(
    conn: Any,
    table: str,
    columns: Optional[Sequence[str]] = None,
    limit: int = 1000,
    custom_patterns: Optional[Sequence[CustomPatternDef]] = None,
) -> Tuple[List[Match], int, List[str]]:
    """Fetch up to `limit` rows from `table` (auto-discovering text columns if none given) and scan them."""
    validate_identifier(table)
    resolved_columns = list(columns) if columns else await discover_text_columns(conn, table)
    if not resolved_columns:
        return [], 0, []
    rows = await fetch_rows(conn, table, resolved_columns, limit)
    return scan_rows(rows, resolved_columns, custom_patterns), len(rows), resolved_columns
