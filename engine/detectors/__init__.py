from typing import List

from . import (
    api_key,
    biometric,
    cnic,
    credit_card,
    dob,
    email,
    gps_coordinates,
    iban_pk,
    identity_combo,
    ip_address,
    mentions,
    mobile,
    mrn,
    ntn,
    passport,
    password,
    vehicle_registration,
)
from .base import Confidence, Match

DETECTORS = [
    cnic,
    iban_pk,
    ntn,
    mobile,
    mrn,
    passport,
    dob,
    identity_combo,
    biometric,
    credit_card,
    email,
    ip_address,
    gps_coordinates,
    api_key,
    password,
    vehicle_registration,
    mentions,
]

_CONFIDENCE_RANK = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}


def _is_outclassed(match: Match, others: List[Match]) -> bool:
    """True if a *different* detector's match fully contains this one and:
    - is strictly more confident (for any containing span, including an
      identical one), or
    - is at least as confident AND the containing span is strictly larger.

    The second clause matters in practice: a keyword meant for an unrelated
    *nearby* field can land inside another match's own context-keyword window
    and push it to the same confidence as the match containing it - e.g. in
    "CNIC: 30001-1000001-2 NTN: 1000001-1", the literal "NTN:" label for the
    second field falls within 40 chars of the CNIC's tail (which NTN's own
    bare-digit pattern also matches), pushing that incidental match to High -
    the same as the CNIC's own High confidence. A strict "must be more
    confident" rule would let that tie survive as a second, spurious entry.
    But two matches for the *exact same span* at equal confidence are treated
    differently on purpose: that's two detectors independently agreeing on
    the exact same text, which deserves to be shown, not silently dropped -
    so equal-confidence-suppression only applies when the containing span is
    strictly bigger, i.e. one detector is explaining substantially more text
    than the other, not just confirming the identical claim."""
    match_rank = _CONFIDENCE_RANK[match.confidence]
    for other in others:
        if other.detector == match.detector:
            continue
        if not (other.start <= match.start and match.end <= other.end):
            continue
        other_rank = _CONFIDENCE_RANK[other.confidence]
        strictly_larger_span = (other.start, other.end) != (match.start, match.end)
        if other_rank > match_rank or (other_rank >= match_rank and strictly_larger_span):
            return True
    return False


def detect_all(text: str) -> List[Match]:
    matches: List[Match] = []
    for module in DETECTORS:
        matches.extend(module.detect(text))

    kept = [m for m in matches if not _is_outclassed(m, matches)]
    return sorted(kept, key=lambda m: m.start)
