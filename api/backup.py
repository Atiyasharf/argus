from datetime import datetime, timezone
from typing import Any, Dict

from api import custom_patterns, custom_policies, history, integrations, schedules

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
