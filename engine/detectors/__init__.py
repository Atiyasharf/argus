from typing import List

from . import cnic, iban_pk, mobile, mrn, ntn
from .base import Confidence, Match

DETECTORS = [cnic, iban_pk, ntn, mobile, mrn]

_CONFIDENCE_RANK = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}


def _is_outclassed(match: Match, others: List[Match]) -> bool:
    """True if a *different* detector's match fully contains this one and is
    strictly more confident about it. This is narrower than general dedup: two
    detectors both matching the same digits at equal confidence (or neither
    containing the other) are both kept, since neither has more claim to being
    right. It only fires when one detector has already explained these exact
    digits with more confidence than the other could muster on its own - e.g.
    NTN's bare-7-digit pattern matching the tail of a dashed CNIC or the last
    7 digits of a MOBILE_PK number. Those aren't two independent findings
    about two different pieces of data, they're one detector confidently
    identifying a span another detector only weakly recognized a substring of."""
    return any(
        other.detector != match.detector
        and other.start <= match.start
        and match.end <= other.end
        and _CONFIDENCE_RANK[other.confidence] > _CONFIDENCE_RANK[match.confidence]
        for other in others
    )


def detect_all(text: str) -> List[Match]:
    matches: List[Match] = []
    for module in DETECTORS:
        matches.extend(module.detect(text))

    kept = [m for m in matches if not _is_outclassed(m, matches)]
    return sorted(kept, key=lambda m: m.start)
