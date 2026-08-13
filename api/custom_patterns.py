import logging
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

import asyncpg

from api.db import get_pool
from engine.detectors.base import Confidence
from engine.detectors.custom import CustomPatternDef, InvalidPattern, validate_pattern
from engine.policy import Tier

logger = logging.getLogger("argus.custom_patterns")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS custom_patterns (
    id UUID PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    pattern TEXT NOT NULL,
    tier TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""
_CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_custom_patterns_enabled ON custom_patterns (enabled)"

# Same per-database-not-per-connection reasoning as history._schema_ready / jobs._schema_ready.
_schema_ready = False

# A custom pattern's name becomes a detector name (`Match.detector`) exactly
# like the built-in CNIC/IBAN_PK/... names - it flows into scan_history, the
# dashboard's results table, and policy tier lookups. Constrained to the same
# shape the built-in ones already use (upper snake case) rather than
# accepting arbitrary text: a name with spaces/punctuation would still
# "work" mechanically, but would break the visual/structural convention
# every other detector name follows and could collide with reserved-looking
# values.
_NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,39}$")

# Never let a user-defined pattern silently shadow a real built-in detector -
# a custom pattern named "CNIC" would have its matches merged into the same
# `detector` field real CNIC matches use, corrupting policy classification
# and history for a type this codebase already has a carefully-validated
# detector for.
_RESERVED_NAMES = frozenset(
    {
        "CNIC", "IBAN_PK", "NTN", "MOBILE_PK", "MRN", "PASSPORT", "DOB", "NAME_ADDRESS_COMBO",
        "BIOMETRIC_DATA", "CREDIT_CARD", "EMAIL", "IP_ADDRESS", "GPS_COORDINATES", "API_KEY",
        "PASSWORD", "VEHICLE_REGISTRATION", "TRANSACTION_RECORD", "PATIENT_RECORD",
        "PRESCRIPTION_LAB_RESULT", "INSURANCE_DETAILS", "CDR", "CHAT_CONTENT", "COURT_RECORD",
        "EMPLOYEE_RECORD", "PERFORMANCE_REVIEW", "CONTRACT", "TRADE_SECRET", "MNA_DOCUMENT",
        "RELIGION", "POLITICAL_AFFILIATION", "ETHNICITY", "SEXUAL_ORIENTATION", "CRIMINAL_RECORD",
    }
)


class InvalidCustomPattern(ValueError):
    """Raised for any user-input problem (bad name, bad regex, duplicate
    name) - the message is shown directly in the dashboard's add-pattern form."""


async def _ensure_schema(conn: asyncpg.pool.PoolConnectionProxy) -> None:
    global _schema_ready
    if _schema_ready:
        return
    await conn.execute(_CREATE_TABLE_SQL)
    await conn.execute(_CREATE_INDEX_SQL)
    _schema_ready = True


def _validate_name(name: str) -> str:
    name = name.strip().upper()
    if not _NAME_PATTERN.match(name):
        raise InvalidCustomPattern(
            "Name must start with a letter and contain only uppercase letters, digits, and "
            "underscores (2-40 characters), e.g. EMPLOYEE_ID"
        )
    if name in _RESERVED_NAMES:
        raise InvalidCustomPattern(f"'{name}' is already a built-in detector name - choose a different name")
    return name


def _validate_tier(tier: str) -> str:
    try:
        return Tier(tier).value
    except ValueError as exc:
        valid = ", ".join(t.value for t in Tier)
        raise InvalidCustomPattern(f"'{tier}' is not a valid sensitivity tier - choose one of: {valid}") from exc


def _row_to_dict(row: asyncpg.Record) -> Dict[str, Any]:
    data = dict(row)
    data["id"] = str(data["id"])
    data["created_at"] = data["created_at"].isoformat()
    return data


async def create_pattern(name: str, pattern: str, tier: str) -> Dict[str, Any]:
    """Validates name shape, tier value, and regex safety (via RE2 - see
    engine/detectors/custom.py) before ever touching the database - a
    pattern that fails any of these is never persisted, so the enabled-
    patterns list loaded per-scan never has to defensively re-validate."""
    name = _validate_name(name)
    tier = _validate_tier(tier)
    try:
        validate_pattern(pattern)
    except InvalidPattern as exc:
        raise InvalidCustomPattern(str(exc)) from exc

    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        pattern_id = uuid.uuid4()
        try:
            row = await conn.fetchrow(
                """
                INSERT INTO custom_patterns (id, name, pattern, tier)
                VALUES ($1, $2, $3, $4)
                RETURNING id, name, pattern, tier, enabled, created_at
                """,
                pattern_id,
                name,
                pattern,
                tier,
            )
        except asyncpg.UniqueViolationError as exc:
            raise InvalidCustomPattern(f"A pattern named '{name}' already exists") from exc
        return _row_to_dict(row)


async def list_patterns(enabled_only: bool = False) -> List[Dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        query = "SELECT id, name, pattern, tier, enabled, created_at FROM custom_patterns"
        if enabled_only:
            query += " WHERE enabled = TRUE"
        query += " ORDER BY created_at DESC"
        rows = await conn.fetch(query)
        return [_row_to_dict(row) for row in rows]


async def update_pattern(
    pattern_id: str,
    name: Optional[str] = None,
    pattern: Optional[str] = None,
    tier: Optional[str] = None,
    enabled: Optional[bool] = None,
) -> Optional[Dict[str, Any]]:
    """Partial update - only the fields actually passed (not None) are
    changed; anything left as None keeps its current stored value. Each
    provided field gets the exact same validation `create_pattern` uses
    (name shape/reserved-name check, RE2 safety, tier value) - editing a
    pattern's regex is exactly as dangerous as creating one with that regex,
    so it can't skip the safety check just because the row already exists."""
    updates: Dict[str, Any] = {}
    if name is not None:
        updates["name"] = _validate_name(name)
    if pattern is not None:
        try:
            validate_pattern(pattern)
        except InvalidPattern as exc:
            raise InvalidCustomPattern(str(exc)) from exc
        updates["pattern"] = pattern
    if tier is not None:
        updates["tier"] = _validate_tier(tier)
    if enabled is not None:
        updates["enabled"] = enabled

    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        if not updates:
            row = await conn.fetchrow(
                "SELECT id, name, pattern, tier, enabled, created_at FROM custom_patterns WHERE id = $1",
                uuid.UUID(pattern_id),
            )
            return _row_to_dict(row) if row else None

        set_clause = ", ".join(f"{column} = ${i + 2}" for i, column in enumerate(updates))
        try:
            row = await conn.fetchrow(
                f"UPDATE custom_patterns SET {set_clause} WHERE id = $1 "
                "RETURNING id, name, pattern, tier, enabled, created_at",
                uuid.UUID(pattern_id),
                *updates.values(),
            )
        except asyncpg.UniqueViolationError as exc:
            raise InvalidCustomPattern(f"A pattern named '{updates.get('name')}' already exists") from exc
        return _row_to_dict(row) if row else None


async def delete_pattern(pattern_id: str) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _ensure_schema(conn)
        row = await conn.fetchrow("DELETE FROM custom_patterns WHERE id = $1 RETURNING id", uuid.UUID(pattern_id))
        return row is not None


async def load_active_patterns() -> Tuple[List[CustomPatternDef], Dict[str, Tier]]:
    """Convenience for every scan endpoint/task: the enabled custom patterns
    as detect_all()-ready definitions, plus a name->tier map for
    classify_matches - called once per scan so a pattern toggled off or
    deleted takes effect on the very next scan, without needing a restart or
    a cache-invalidation mechanism.

    Confidence is fixed at Medium for every custom-pattern match: there's no
    format validation/checksum to earn a higher tier from the way CNIC's
    mod-97 or a Luhn-checked card number can, but it's also not a loose
    coincidental guess the way an un-contextualized NTN match is - the user
    wrote this exact pattern on purpose, so Low would undersell it as much
    as High would oversell it.
    """
    rows = await list_patterns(enabled_only=True)
    defs = [CustomPatternDef(name=row["name"], pattern=row["pattern"], confidence=Confidence.MEDIUM) for row in rows]
    tiers = {row["name"]: Tier(row["tier"]) for row in rows}
    return defs, tiers
