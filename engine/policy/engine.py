import functools
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Sequence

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
def load_policy_pack(name: str = "default") -> Dict[str, Tier]:
    path = POLICIES_DIR / f"{name}.yaml"
    if not path.exists():
        raise ValueError(f"Unknown policy pack: {name!r}")

    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}

    tiers = data.get("tiers", {})
    resolved: Dict[str, Tier] = {}
    for detector, tier_name in tiers.items():
        try:
            resolved[detector] = Tier(tier_name)
        except ValueError:
            raise ValueError(f"Policy pack {name!r} has an invalid tier {tier_name!r} for detector {detector!r}")
    return resolved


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
