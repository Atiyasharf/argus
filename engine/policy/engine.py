import functools
from enum import Enum
from pathlib import Path
from typing import Dict, List, Sequence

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


def classify_match(match: Match, pack: Dict[str, Tier]) -> Tier:
    # Fail closed: a detector type the pack doesn't mention yet (e.g. a newly
    # added detector nobody has classified) is treated as the most sensitive
    # tier rather than silently falling through to Public.
    return pack.get(match.detector, Tier.RESTRICTED)


def classify_matches(matches: Sequence[Match], policy: str = "default") -> List[Tier]:
    """Per-match tiers, parallel to `matches`, using the given policy pack."""
    pack = load_policy_pack(policy)
    return [classify_match(match, pack) for match in matches]


def overall_tier(tiers: Sequence[Tier]) -> Tier:
    """Document-level rollup: the single highest tier among all matches (Public if none)."""
    if not tiers:
        return Tier.PUBLIC
    return max(tiers, key=_tier_rank)
