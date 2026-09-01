import json
import logging
import uuid
from typing import Any, Dict, List, Optional, Sequence

import asyncpg

from api.config import SCAN_HISTORY_RETENTION_DAYS
from api.db import get_pool

logger = logging.getLogger("argus.history")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS scan_history (
    id UUID PRIMARY KEY,
    scan_type TEXT NOT NULL,
    mode TEXT NOT NULL,
    policy TEXT NOT NULL,
    classification TEXT NOT NULL,
    match_count INTEGER NOT NULL,
    source JSONB NOT NULL DEFAULT '{}'::jsonb,
    matches JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    triggered_by TEXT
)
"""
# Covers deployments whose scan_history table already existed before
# triggered_by was added - CREATE TABLE IF NOT EXISTS only applies the full
# schema above to a *new* table (same reasoning as jobs.py's
# _ALTER_ADD_RETRIED_FROM_SQL). Nullable and untyped beyond TEXT on purpose:
# it holds either a Keycloak user's email or the literal string "api-key" (see
# POST /scan in api/main.py) or NULL for every scan-submission endpoint not
# yet migrated to role-based auth (claude_code_user_management_prompt.md's
# Phase A covers POST /scan only).
_ALTER_ADD_TRIGGERED_BY_SQL = "ALTER TABLE scan_history ADD COLUMN IF NOT EXISTS triggered_by TEXT"
_CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_scan_history_created_at ON scan_history (created_at DESC)"

# Schema is per-database, not per-connection, so this only needs to happen once per
# process even though many pooled connections flow through _ensure_schema below -
# IF NOT EXISTS makes re-running it harmless, but there's no reason to pay for the
# round trip on every call once we already know it's there.
_schema_ready = False


async def _ensure_schema(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    global _schema_ready
    if _schema_ready:
        return
    await conn.execute(_CREATE_TABLE_SQL)
    await conn.execute(_ALTER_ADD_TRIGGERED_BY_SQL)
    await conn.execute(_CREATE_INDEX_SQL)
    _schema_ready = True


def _strip_matched_text(match: Dict[str, Any]) -> Dict[str, Any]:
    """The one place that guarantees actual matched values never reach this table -
    only structural metadata (type, tier, confidence, span, source location)."""
    return {key: value for key, value in match.items() if key != "text"}


async def _delete_expired(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    """Retention enforcement, piggybacked on every write rather than a separate
    scheduled job - no new infrastructure needed, and the created_at index makes
    this cheap even when it deletes nothing. Runs opportunistically: cleanup only
    happens when scans are actively occurring, which is fine for an audit table."""
    await conn.execute(
        "DELETE FROM scan_history WHERE created_at < now() - make_interval(days => $1)",
        SCAN_HISTORY_RETENTION_DAYS,
    )


async def record_scan(
    scan_id: str,
    scan_type: str,
    mode: str,
    policy: str,
    classification: str,
    matches: Sequence[Dict[str, Any]],
    source: Dict[str, Any],
    triggered_by: Optional[str] = None,
) -> None:
    """Fire-and-forget audit write. Never raises - a history-recording failure
    must not take down the actual scan response the caller is waiting on."""
    stripped = [_strip_matched_text(m) for m in matches]
    try:
        pool = await get_pool()
    except Exception:
        logger.exception("Could not connect to Postgres to record scan history")
        return

    try:
        async with pool.acquire() as conn:
            await _ensure_schema(conn)

            try:
                await _delete_expired(conn)
            except Exception:
                # Not fatal - a failed cleanup pass shouldn't block recording this scan.
                logger.exception("Could not delete expired scan history rows")

            await conn.execute(
                """
                INSERT INTO scan_history
                    (id, scan_type, mode, policy, classification, match_count, source, matches, triggered_by)
                VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8::jsonb, $9)
                ON CONFLICT (id) DO NOTHING
                """,
                uuid.UUID(scan_id),
                scan_type,
                mode,
                policy,
                classification,
                len(stripped),
                json.dumps(source),
                json.dumps(stripped),
                triggered_by,
            )
    except Exception:
        logger.exception("Could not write scan history")


def _row_to_dict(row: asyncpg.Record) -> Dict[str, Any]:
    data = dict(row)
    data["id"] = str(data["id"])
    data["created_at"] = data["created_at"].isoformat()
    if isinstance(data.get("source"), str):
        data["source"] = json.loads(data["source"])
    if "matches" in data and isinstance(data["matches"], str):
        data["matches"] = json.loads(data["matches"])
    return data


async def list_scans(limit: int = 50, scan_type: Optional[str] = None) -> List[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        columns = "id, scan_type, mode, policy, classification, match_count, source, created_at, triggered_by"
        if scan_type:
            rows = await conn.fetch(
                f"SELECT {columns} FROM scan_history WHERE scan_type = $1 ORDER BY created_at DESC LIMIT $2",
                scan_type,
                limit,
            )
        else:
            rows = await conn.fetch(f"SELECT {columns} FROM scan_history ORDER BY created_at DESC LIMIT $1", limit)
        return [_row_to_dict(row) for row in rows]


async def count_by_classification() -> Dict[str, int]:
    """Aggregate counts computed server-side, not derived from a fetched-and-
    capped row list - list_scans's `limit` is capped at 200 (see api/main.py),
    so a dashboard deriving "total scans" or a tier breakdown from a fetched
    page's length would silently stop growing/skew once real history passed
    200 rows. Returns every classification key at 0 if it has no rows, not
    just the ones present, so callers don't need their own defaulting."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch("SELECT classification, COUNT(*) AS count FROM scan_history GROUP BY classification")
        counts = {"public": 0, "internal": 0, "confidential": 0, "restricted": 0}
        for row in rows:
            counts[row["classification"]] = row["count"]
        return counts


async def count_matches_by_classification() -> Dict[str, int]:
    """Same idea as count_by_classification, but counting individual *matches*
    (unnested from each row's `matches` JSONB array) rather than scans. A
    scan's own `classification` is only its single highest-tier match
    (engine/policy's overall_tier) - a 500-record file with even one
    restricted-tier hit counts entirely as `restricted` there, silently
    hiding however many confidential/internal/public matches it also
    contains. This answers a different question: across all of history, how
    many individual findings landed at each tier, regardless of what any one
    scan's overall rollup was."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch(
            """
            SELECT elem->>'sensitivity' AS sensitivity, COUNT(*) AS count
            FROM scan_history, jsonb_array_elements(matches) AS elem
            GROUP BY elem->>'sensitivity'
            """
        )
        counts = {"public": 0, "internal": 0, "confidential": 0, "restricted": 0}
        for row in rows:
            if row["sensitivity"] in counts:
                counts[row["sensitivity"]] = row["count"]
        return counts


# "Where does sensitive data actually live" - one row per distinct source
# (a file, a database table, an S3 object, a file under a scanned local
# folder), not one row per *scan* the way list_scans is. A single-source scan
# (file / db-one-table / s3-one-object) already carries its own identity in
# `source`; a multi-source scan (db_discover / s3_prefix / folder) doesn't -
# each of ITS tables/objects/files only shows up as a `table`/`key`/`path`
# field on the individual matches inside it (see
# db_dispatch.discover_and_scan_database's and folder.scan_folder's per-match
# tagging), so those get unnested via jsonb_array_elements the same way
# count_matches_by_classification already does, one branch per (scan_type,
# source shape) combined with UNION ALL.
#
# `db` and `db_discover` share the same "db_table" source_kind (a table
# named "customers" found either way is treated as the same source), and
# likewise `s3`/`s3_prefix` share "s3_object" - this is a real, accepted
# limitation, not an oversight: nothing here records which *database server*
# or DSN a table came from (the DSN is deliberately never persisted - see
# scan_db_task), so two different databases each happening to have a table
# named "customers" are indistinguishable and will merge into one row. S3
# objects don't have this problem (bucket+key is a real global identity), and
# neither does `folder` - LOCAL_SCAN_ROOT is a single server-side root, so a
# relative path within it is already a real, unambiguous identity, needing
# no separate merge partner the way `db`/`s3` have `db_discover`/`s3_prefix`.
#
# `folder_upload` (a browser <input webkitdirectory> upload, no
# LOCAL_SCAN_ROOT involved) shares `file`'s source_kind rather than
# `folder_file`'s - deliberately: `folder_file` means "a path relative to
# this server's one configured root", a real persistent identity, while an
# uploaded folder's relative paths are exactly as ephemeral as a plain `file`
# upload's filename already is (nothing ties either back to a specific
# machine or session). Two unrelated uploads that happen to both contain
# "notes.txt" merge into one row either way - the same accepted weak-identity
# tradeoff `file` already makes, just extended to folder uploads instead of
# invented anew for them. `archive` (a scanned .zip/.tar/.gz/.7z, its members
# unnested the same way) shares this reasoning and this source_kind too.
#
# Every branch filters out `public`-tier results - a "map" of where
# sensitive data lives isn't useful cluttered with entries confirming a
# source has nothing sensitive in it; showing only sources with an actual
# above-public finding keeps every row on this page meaningful. This also
# sidesteps an asymmetry that would otherwise exist: a single-source scan's
# own `classification` is recorded even at zero matches (so a clean file/
# table/object would show as "public"), but a clean table/object *within* a
# db_discover/s3_prefix scan produces no match row at all to unnest - public-
# tier entries would appear for some clean sources and not others depending
# on which scan type found them, an inconsistency worse than just excluding
# public everywhere.
_DATA_MAP_SQL = """
WITH sources AS (
    SELECT 'file' AS source_kind, source->>'filename' AS source_key,
           classification AS tier, created_at, id AS scan_id
    FROM scan_history
    WHERE scan_type = 'file' AND source->>'filename' IS NOT NULL
        AND classification != 'public'

    UNION ALL
    SELECT 'db_table', source->>'table', classification, created_at, id
    FROM scan_history
    WHERE scan_type = 'db' AND source->>'table' IS NOT NULL
        AND classification != 'public'

    UNION ALL
    SELECT 'db_table', elem->>'table', elem->>'sensitivity', created_at, id
    FROM scan_history, jsonb_array_elements(matches) AS elem
    WHERE scan_type = 'db_discover' AND elem->>'table' IS NOT NULL
        AND elem->>'sensitivity' != 'public'

    UNION ALL
    SELECT 's3_object', (source->>'bucket') || '/' || (source->>'key'), classification, created_at, id
    FROM scan_history
    WHERE scan_type = 's3' AND source->>'bucket' IS NOT NULL AND source->>'key' IS NOT NULL
        AND classification != 'public'

    UNION ALL
    SELECT 's3_object', (source->>'bucket') || '/' || (elem->>'key'), elem->>'sensitivity', created_at, id
    FROM scan_history, jsonb_array_elements(matches) AS elem
    WHERE scan_type = 's3_prefix' AND elem->>'key' IS NOT NULL
        AND elem->>'sensitivity' != 'public'

    UNION ALL
    -- folder scans (engine/connectors/folder.py) are always multi-file, like
    -- db_discover/s3_prefix - there's no "single file" folder scan shape to
    -- also union in a top-level-source branch for.
    SELECT 'folder_file', elem->>'path', elem->>'sensitivity', created_at, id
    FROM scan_history, jsonb_array_elements(matches) AS elem
    WHERE scan_type = 'folder' AND elem->>'path' IS NOT NULL
        AND elem->>'sensitivity' != 'public'

    UNION ALL
    -- folder_upload (browser folder upload) shares 'file's source_kind, not
    -- 'folder_file's - see the comment above this CTE for why.
    SELECT 'file', elem->>'path', elem->>'sensitivity', created_at, id
    FROM scan_history, jsonb_array_elements(matches) AS elem
    WHERE scan_type = 'folder_upload' AND elem->>'path' IS NOT NULL
        AND elem->>'sensitivity' != 'public'

    UNION ALL
    -- archive (engine/connectors/archive.py) shares 'file's source_kind for
    -- the exact same reason folder_upload does - an in-archive member path
    -- has no persistent identity beyond "some upload once contained a file
    -- at this path", not a real, stable location the way folder_file's
    -- LOCAL_SCAN_ROOT-relative path is.
    SELECT 'file', elem->>'path', elem->>'sensitivity', created_at, id
    FROM scan_history, jsonb_array_elements(matches) AS elem
    WHERE scan_type = 'archive' AND elem->>'path' IS NOT NULL
        AND elem->>'sensitivity' != 'public'
),
ranked AS (
    SELECT *,
        CASE tier
            WHEN 'restricted' THEN 4
            WHEN 'confidential' THEN 3
            WHEN 'internal' THEN 2
            ELSE 1
        END AS tier_rank
    FROM sources
)
SELECT
    source_kind,
    source_key,
    MAX(tier_rank) AS highest_tier_rank,
    MAX(created_at) AS last_scanned_at,
    COUNT(DISTINCT scan_id) AS scan_count,
    (array_agg(scan_id ORDER BY created_at DESC))[1] AS latest_scan_id
FROM ranked
GROUP BY source_kind, source_key
ORDER BY highest_tier_rank DESC, last_scanned_at DESC
LIMIT $1
"""

_TIER_RANK_NAMES = {4: "restricted", 3: "confidential", 2: "internal", 1: "public"}


async def data_map(limit: int = 200) -> List[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        rows = await conn.fetch(_DATA_MAP_SQL, limit)
        return [
            {
                "source_kind": row["source_kind"],
                "source_key": row["source_key"],
                "classification": _TIER_RANK_NAMES[row["highest_tier_rank"]],
                "last_scanned_at": row["last_scanned_at"].isoformat(),
                "scan_count": row["scan_count"],
                "latest_scan_id": str(row["latest_scan_id"]),
            }
            for row in rows
        ]


async def get_scan(scan_id: str) -> Optional[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow("SELECT * FROM scan_history WHERE id = $1", uuid.UUID(scan_id))
        return _row_to_dict(row) if row else None


async def delete_scan(scan_id: str) -> bool:
    """Manual deletion on demand, unlike record_scan this is NOT fire-and-forget -
    a caller who explicitly asked to delete a record needs to know whether it
    actually happened, so failures propagate normally rather than being logged
    and swallowed. Returns whether a row was actually deleted."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow("DELETE FROM scan_history WHERE id = $1 RETURNING id", uuid.UUID(scan_id))
        return row is not None
