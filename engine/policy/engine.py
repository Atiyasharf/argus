import functools
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import yaml

from ..detectors.base import Match

POLICIES_DIR = Path(__file__).resolve().parents[2] / "policies"

TIER_ORDER = ["public", "internal", "confidential", "restricted"]


class Tier(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


def _tier_rank(tier: Tier) -> int:
    return TIER_ORDER.index(tier.value)


@functools.lru_cache(maxsize=None)
def _load_pack_file(name: str) -> Dict[str, Any]:
    """Raw parsed YAML for one pack - shared by load_policy_pack (tiers only,
    the hot per-scan path) and get_pack_info (name/description too, for the
    dashboard's Standards page - see api/main.py's GET /policies/packs).
    Cached same as load_policy_pack itself: these files only change via a
    code/content deploy, never at runtime."""
    path = POLICIES_DIR / f"{name}.yaml"
    if not path.exists():
        raise ValueError(f"Unknown policy pack: {name!r}")
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_policy_pack(name: str = "default") -> Dict[str, Tier]:
    data = _load_pack_file(name)
    tiers = data.get("tiers", {})
    resolved: Dict[str, Tier] = {}
    for detector, tier_name in tiers.items():
        try:
            resolved[detector] = Tier(tier_name)
        except ValueError:
            raise ValueError(f"Policy pack {name!r} has an invalid tier {tier_name!r} for detector {detector!r}")
    return resolved


def get_pack_info(name: str) -> Dict[str, Any]:
    """name/description/tiers for one pack, for display rather than
    classification - the dashboard's Standards page shows this so a user can
    see what a pack is and how it classifies data without reading the YAML
    file directly on GitHub."""
    data = _load_pack_file(name)
    return {
        "name": data.get("name", name),
        "description": (data.get("description") or "").strip(),
        "tiers": load_policy_pack(name),
    }


def list_builtin_packs() -> List[Dict[str, Any]]:
    """Every shipped policies/*.yaml pack, discovered by scanning the
    directory rather than a hardcoded name list - a new pack (built-in or
    community-contributed per policies/CONTRIBUTING.md) shows up here the
    moment its file exists, with no code change needed."""
    names = sorted(path.stem for path in POLICIES_DIR.glob("*.yaml"))
    return [get_pack_info(name) for name in names]


def classify_match(match: Match, pack: Dict[str, Tier], custom_tiers: Optional[Dict[str, Tier]] = None) -> Tier:
    # A user-defined custom pattern (engine/detectors/custom.py) isn't in any
    # shipped policies/*.yaml pack - it's per-installation, stored in the
    # database, not part of Argus's own config - so it's checked first,
    # independent of which policy pack is selected (a custom pattern has one
    # tier the user picked when creating it, not a per-pack variation the
    # way built-in detectors can have). Falls through to the pack, and then
    # fails closed the same way as before: a detector type neither custom_tiers
    # nor the pack mentions is treated as the most sensitive tier rather than
    # silently falling through to Public.
    if custom_tiers and match.detector in custom_tiers:
        return custom_tiers[match.detector]
    return pack.get(match.detector, Tier.RESTRICTED)


def classify_matches(
    matches: Sequence[Match], policy: str = "default", custom_tiers: Optional[Dict[str, Tier]] = None
) -> List[Tier]:
    """Per-match tiers, parallel to `matches`, using the given policy pack."""
    pack = load_policy_pack(policy)
    return [classify_match(match, pack, custom_tiers) for match in matches]


def overall_tier(tiers: Sequence[Tier]) -> Tier:
    """Document-level rollup: the single highest tier among all matches (Public if none)."""
    if not tiers:
        return Tier.PUBLIC
    return max(tiers, key=_tier_rank)
