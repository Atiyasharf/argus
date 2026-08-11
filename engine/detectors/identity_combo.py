import re
from typing import List

from .base import Confidence, Match

NAME = "NAME_ADDRESS_COMBO"

# Neither a person's name nor their address has a matchable *format* the way
# CNIC/IBAN/NTN do - "John Smith" and "House 12, Street 4, Lahore" are just
# free text, indistinguishable by shape from any other prose. What real data-
# protection practice (and Pakistan's still-unenacted PDPB draft, which names
# "full name" alongside DOB as sensitive) treats as identity-establishing
# isn't either field alone, but the *combination*: a name plus enough
# location detail to find that person. So this detector doesn't try to
# recognize a name or an address individually - it only fires when explicitly
# LABELED Name and Address fields sit close together, the way a form or
# record row does. A bare name or bare address elsewhere in a document, with
# no such pairing, is not something this detector reports; that's a real,
# known coverage gap (see docs/architecture.md), not an oversight.
#  A value capture that only runs to end-of-line was too greedy on real
# single-line records (e.g. a CSV-flattened row): "Address: House 1, Lahore,
# Card: 4111 1111 1111 1111" would swallow the card number right into the
# address value, and - because the resulting combo match then *contained*
# the card number's span at equal-or-higher confidence - it silently
# suppressed the real CREDIT_CARD match entirely via detect_all's
# containment suppression. Stopping the capture (non-greedy) at the next
# "Label:"-looking token, not just end-of-line, fixes that without losing
# genuine multi-word address/name text (a plain comma inside an address like
# "House 1, Lahore" isn't itself a label and doesn't stop the capture).
_NEXT_FIELD_BOUNDARY = r"(?=\s*(?:,\s*)?[A-Z][A-Za-z]{2,24}\s*:|[\n\r]|$)"
_NAME_LABEL = re.compile(rf"\b(?:Full\s+Name|Name)\s*[:\-]\s*(\S[^\n\r]{{0,79}}?){_NEXT_FIELD_BOUNDARY}", re.IGNORECASE)
_ADDRESS_LABEL = re.compile(rf"\bAddress\s*[:\-]\s*(\S[^\n\r]{{0,119}}?){_NEXT_FIELD_BOUNDARY}", re.IGNORECASE)

# How close a Name field and an Address field need to be to count as "the
# same record" - wide enough to cover a name on one line and an address a
# line or two later in a form, narrow enough not to pair two unrelated
# people's fields from opposite ends of a long document.
_PAIRING_WINDOW = 300


def _looks_like_a_name(value: str) -> bool:
    """Cheap plausibility check, not real name validation (there's no such
    thing without a name database or NLP, neither of which this codebase
    has): at least two space-separated word-like tokens, mostly letters -
    filters out a labeled field left blank, or one that isn't actually a
    name ("Name: N/A")."""
    tokens = value.split()
    if len(tokens) < 2:
        return False
    letters = sum(c.isalpha() for c in value)
    return letters >= len(value) * 0.6


def detect(text: str) -> List[Match]:
    name_matches = list(_NAME_LABEL.finditer(text))
    address_matches = list(_ADDRESS_LABEL.finditer(text))
    if not name_matches or not address_matches:
        return []

    matches = []
    paired_addresses = set()
    for name_m in name_matches:
        best = None
        best_distance = None
        for i, addr_m in enumerate(address_matches):
            if i in paired_addresses:
                continue
            distance = max(name_m.start(), addr_m.start()) - min(name_m.end(), addr_m.end())
            if distance < 0:
                distance = 0
            if distance > _PAIRING_WINDOW:
                continue
            if best_distance is None or distance < best_distance:
                best, best_distance, best_index = addr_m, distance, i

        if best is None:
            continue
        paired_addresses.add(best_index)

        span_start = min(name_m.start(), best.start())
        span_end = max(name_m.end(), best.end())
        name_value = name_m.group(1).strip()

        confidence = Confidence.HIGH if _looks_like_a_name(name_value) else Confidence.MEDIUM

        matches.append(
            Match(
                detector=NAME,
                text=text[span_start:span_end],
                start=span_start,
                end=span_end,
                confidence=confidence,
                metadata={"name_looks_plausible": _looks_like_a_name(name_value)},
            )
        )
    return matches
