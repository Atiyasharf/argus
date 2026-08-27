import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "CNIC"

# XXXXX-XXXXXXX-X (dashed) or a plain 13-digit run with no separators.
PATTERN = re.compile(r"\b(?:\d{5}-\d{7}-\d|\d{13})\b")

CONTEXT_KEYWORDS = [
    "cnic",
    "nic number",
    "identity card",
    "national identity",
    "شناختی کارڈ",
    "قومی شناختی",
    # Roman Urdu transliterations of the two Urdu-script phrases above -
    # common in typed prose from Urdu speakers using a Latin keyboard.
    "shanakhti card",
    "qaumi shanakhti",
]


def _structurally_valid(digits: str) -> bool:
    """Format is already enforced by the regex; this checks the digits aren't an obvious fake.

    Real CNICs never repeat a single digit across all 13 positions, and the
    leading digit encodes a NADRA division code, so it isn't 0.
    """
    if len(digits) != 13 or not digits.isdigit():
        return False
    if len(set(digits)) == 1:
        return False
    if digits[0] == "0":
        return False
    return True


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        raw = m.group()
        has_separators = "-" in raw
        digits = raw.replace("-", "")
        valid = _structurally_valid(digits)

        if has_nearby_keyword(text, m.start(), m.end(), CONTEXT_KEYWORDS):
            confidence = Confidence.HIGH
        elif valid and has_separators:
            confidence = Confidence.MEDIUM
        else:
            # A bare 13-digit run with no XXXXX-XXXXXXX-X grouping is far less
            # distinctively CNIC-shaped than the dashed form - invoice numbers,
            # tracking codes, etc. can easily be 13 digits too - so unlike the
            # dashed form, it needs context to be trusted above Low even when
            # structurally plausible. Same reasoning as NTN's bare digits.
            confidence = Confidence.LOW

        matches.append(
            Match(
                detector=NAME,
                text=raw,
                start=m.start(),
                end=m.end(),
                confidence=confidence,
                metadata={"structurally_valid": valid, "has_separators": has_separators},
            )
        )
    return matches
