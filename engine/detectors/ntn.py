import re
from typing import List, Optional

from .base import Confidence, Match, has_nearby_keyword

NAME = "NTN"

# 7 digits, optionally followed by a hyphen and a single check digit. This is
# the *company/business* NTN format. For individual taxpayers, FBR uses the
# 13-digit CNIC itself as the NTN (not a separate number) - that case doesn't
# need a pattern here, since the CNIC detector already matches the same
# digit run at its own (higher, `restricted`) tier. It'll be labeled "CNIC"
# rather than "NTN" in an individual-tax context, but nothing goes
# undetected or under-classified as a result.
PATTERN = re.compile(r"\b\d{7}(-\d)?\b")

CONTEXT_KEYWORDS = [
    "ntn",
    "fbr",
    "national tax number",
    "tax registration",
    # Urdu-script and Roman Urdu for "national tax number" / "tax registration".
    "قومی ٹیکس نمبر",
    "ٹیکس رجسٹریشن",
    "qaumi tax number",
]

# FBR does not publish an official NTN check-digit algorithm, so this is a
# heuristic weighted mod-10 scheme used only to distinguish "looks deliberate"
# from "looks like a coincidental 7-digit number" — it is not authoritative.
_WEIGHTS = [2, 3, 4, 5, 6, 7, 8]


def _expected_check_digit(digits: str) -> int:
    total = sum(int(d) * w for d, w in zip(digits, _WEIGHTS))
    return total % 10


def _check_digit_valid(digits: str, check_digit: str) -> bool:
    return _expected_check_digit(digits) == int(check_digit)


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        raw = m.group()
        base_digits = raw[:7]
        check_group: Optional[str] = m.group(1)

        checksum_valid = False
        if check_group:
            checksum_valid = _check_digit_valid(base_digits, check_group[1:])

        if has_nearby_keyword(text, m.start(), m.end(), CONTEXT_KEYWORDS):
            confidence = Confidence.HIGH
        elif checksum_valid:
            confidence = Confidence.MEDIUM
        else:
            # Bare 7-digit numbers are common coincidences (e.g. phone
            # extensions, order IDs) so without context they stay Low even
            # if the digits happen to be well-formed.
            confidence = Confidence.LOW

        matches.append(
            Match(
                detector=NAME,
                text=raw,
                start=m.start(),
                end=m.end(),
                confidence=confidence,
                metadata={"checksum_valid": checksum_valid, "has_check_digit": bool(check_group)},
            )
        )
    return matches
