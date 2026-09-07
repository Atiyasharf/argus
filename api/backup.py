import asyncio
import gzip
from datetime import datetime, timezone
from typing import Any, Dict, List

from api import custom_patterns, custom_policies, history, integrations, schedules
from api.config import DATABASE_URL

# No row-count cap, unlike GET /scans (capped at 200 - see api/main.py) - a
# backup is explicitly asking for everything, not a paginated view of it.
_ALL_SCANS_LIMIT = 1_000_000

VALID_SCOPES = ("all", "scans", "policies")


async def _export_scans() -> Dict[str, Any]:
    return {"scans": await history.list_scans(limit=_ALL_SCANS_LIMIT)}


async def _export_policies() -> Dict[str, Any]:
    return {
        "custom_patterns": await custom_patterns.list_patterns(),
        "custom_policies": await custom_policies.list_policies(),
    }


async def export_backup(scope: str) -> Dict[str, Any]:
    """Builds the JSON payload for GET /backup. Deliberately excludes secrets
    that can't be meaningfully exported anyway: integrations only ever expose
    a key_hash (api/integrations.py never stores the plaintext key), and
    schedules' dsn_encrypted/file_content blobs stay out for the same reason
    api/schedules.py's own _PUBLIC_COLUMNS already excludes them from every
    other response. Restoring a schedule or integration from a backup would
    still need its secret re-entered by hand - this captures everything else.
    """
    if scope == "scans":
        data = await _export_scans()
    elif scope == "policies":
        data = await _export_policies()
    elif scope == "all":
        data = {
            **(await _export_scans()),
            **(await _export_policies()),
            "integrations": await integrations.list_integrations(),
            "schedules": await schedules.list_schedules(),
        }
    else:
        raise ValueError(f"scope must be one of {VALID_SCOPES}, got {scope!r}")

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": scope,
        **data,
    }


class DatabaseBackupError(Exception):
    """Raised when pg_dump can't run or exits non-zero - surfaced to the
    caller as a clean 500 with the real reason, not a raw stack trace."""


async def export_database_dump() -> bytes:
    """A real `pg_dump` (plain SQL, gzip-compressed), distinct from
    export_backup's app-level JSON export above - this is a byte-for-byte
    restorable copy of the whole database (schema + every table, including
    ones the JSON export deliberately leaves out, like jobs and raw
    scheduled_scans rows), meant for disaster recovery / migrating to a new
    host, not for browsing.

    --no-owner/--no-privileges strip this deployment's specific role names
    (e.g. `argus`) out of the dump, so it restores cleanly into a database
    owned by a differently-named role on another host, rather than failing
    on ownership/GRANT statements for a role that doesn't exist there.

    Requires the postgresql-client-16 package in the api image (see
    deploy/api.Dockerfile) - matching the server's major version, since
    pg_dump cannot dump from a Postgres server newer than itself.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            "pg_dump", DATABASE_URL, "--no-owner", "--no-privileges", "--format=plain",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise DatabaseBackupError(
            "pg_dump is not available in this deployment - rebuild the api image from the latest deploy/api.Dockerfile"
        ) from exc

    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise DatabaseBackupError(f"pg_dump failed: {stderr.decode(errors='replace').strip()}")
    return gzip.compress(stdout)


async def _import_patterns(items: Any) -> Dict[str, Any]:
    if not isinstance(items, list):
        return {"created": 0, "skipped": 0, "errors": ["custom_patterns is missing or not a list - skipped"]}

    existing_names = {row["name"] for row in await custom_patterns.list_patterns()}
    created = skipped = 0
    errors: List[str] = []
    for item in items:
        try:
            name = str(item["name"]).strip().upper()
        except (KeyError, TypeError):
            errors.append("a pattern entry is missing its name - skipped")
            continue
        if name in existing_names:
            skipped += 1
            continue
        try:
            row = await custom_patterns.create_pattern(item["name"], item["pattern"], item["tier"])
        except (custom_patterns.InvalidCustomPattern, KeyError) as exc:
            errors.append(f"{name}: {exc}")
            continue
        # A backed-up pattern that was disabled should come back disabled too -
        # create_pattern always makes a new one enabled, matching a normal
        # from-scratch creation, so this is the one field worth reconciling
        # after the fact rather than losing silently.
        if item.get("enabled") is False:
            await custom_patterns.update_pattern(row["id"], enabled=False)
        created += 1
        existing_names.add(name)
    return {"created": created, "skipped": skipped, "errors": errors}


async def _import_policies(items: Any) -> Dict[str, Any]:
    if not isinstance(items, list):
        return {"created": 0, "skipped": 0, "errors": ["custom_policies is missing or not a list - skipped"]}

    existing_names = {row["name"] for row in await custom_policies.list_policies()}
    created = skipped = 0
    errors: List[str] = []
    for item in items:
        try:
            name = str(item["name"]).strip()
        except (KeyError, TypeError):
            errors.append("a policy entry is missing its name - skipped")
            continue
        if name in existing_names:
            skipped += 1
            continue
        try:
            await custom_policies.create_policy(item["name"], item["tiers"])
        except (custom_policies.InvalidCustomPolicy, KeyError) as exc:
            errors.append(f"{name}: {exc}")
            continue
        created += 1
        existing_names.add(name)
    return {"created": created, "skipped": skipped, "errors": errors}


async def import_backup(data: Dict[str, Any]) -> Dict[str, Any]:
    """Restores custom patterns and custom policies from a JSON backup
    (export_backup's own output, any scope that included them). Additive and
    idempotent by name, never overwrites - an entry whose name already
    exists here is counted as `skipped`, not replaced, so restoring the same
    backup twice (or onto a deployment that already has some of these) is
    always safe to re-run.

    Deliberately does not restore scans, schedules, or integrations:
    scan_history is an audit trail, not configuration to replay back in;
    schedules/integrations lose their real secrets (DSN, API key) on export
    (see export_backup above) and would come back broken - re-entering those
    by hand is the only correct path, restoring the row itself would just be
    a dead entry that looks configured but isn't.
    """
    return {
        "patterns": await _import_patterns(data.get("custom_patterns")),
        "policies": await _import_policies(data.get("custom_policies")),
    }
