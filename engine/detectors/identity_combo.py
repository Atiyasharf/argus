import re
from typing import List

from .base import NEXT_LABELED_FIELD_BOUNDARY, Confidence, Match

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
# Urdu-script (نام/پورا نام = "name"/"full name", پتہ = "address") and Roman
# Urdu (Naam, Pata) label alternatives alongside the English ones.
_NAME_LABEL = re.compile(
    rf"\b(?:Full\s+Name|Name|پورا\s*نام|نام|Poora\s*Naam|Naam)\s*[:\-]\s*(\S[^\n\r]{{0,79}}?){NEXT_LABELED_FIELD_BOUNDARY}",
    re.IGNORECASE,
)
_ADDRESS_LABEL = re.compile(
    rf"\b(?:Address|پتہ|Pata)\s*[:\-]\s*(\S[^\n\r]{{0,119}}?){NEXT_LABELED_FIELD_BOUNDARY}", re.IGNORECASE
)

# A single combined label - real forms/exports routinely have one column or
# field for both together (e.g. a "Full Name + Address" spreadsheet column
# holding "Test User 1, House 1, Street 2, Islamabad" as one comma-separated
# value, with no separate "Name:"/"Address:" labels inside the cell at all).
# The combined label itself already declares "this is a name+address combo"
# - stronger signal than the separate-labels pairing heuristic below, so
# this reaches High confidence directly rather than depending on
# _looks_like_a_name.
_COMBINED_LABEL = re.compile(
    rf"\b(?:(?:Full\s+)?Name\s*(?:and|/|&|\+)\s*Address|نام\s*(?:اور|/)\s*پتہ|Naam\s*(?:aur|/)\s*Pata)"
    rf"\s*[:\-]\s*(\S[^\n\r]{{0,159}}?){NEXT_LABELED_FIELD_BOUNDARY}",
    re.IGNORECASE,
)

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
    matches: List[Match] = []

    combined_spans = []
    for m in _COMBINED_LABEL.finditer(text):
        combined_spans.append((m.start(), m.end()))
        matches.append(
            Match(
                detector=NAME,
                text=text[m.start() : m.end()],
                start=m.start(),
                end=m.end(),
                confidence=Confidence.HIGH,
                metadata={"kind": "combined_label"},
            )
        )

    # Both label patterns are bare word-boundary matches with no lookbehind,
    # so "Address:" inside "Full Name + Address:" is itself a valid substring
    # match for _ADDRESS_LABEL (and "Name" alone would be for _NAME_LABEL, if
    # a combined label didn't require a colon directly after it). Excluding
    # anything already inside a combined-label span stops a bogus extra pair
    # forming between that embedded "Address:" and an unrelated real "Name:"
    # label elsewhere in the same record - which, unfiltered, produced a
    # match spanning everything in between the two, swallowing whatever
    # other fields happened to sit between them.
    name_matches = [m for m in _NAME_LABEL.finditer(text) if not any(s <= m.start() < e for s, e in combined_spans)]
    address_matches = [m for m in _ADDRESS_LABEL.finditer(text) if not any(s <= m.start() < e for s, e in combined_spans)]
    if not name_matches or not address_matches:
        return matches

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
