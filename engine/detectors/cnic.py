import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "CNIC"

PATTERN = re.compile(r"\b\d{5}-\d{7}-\d\b")

CONTEXT_KEYWORDS = [
    "cnic",
    "nic number",
    "identity card",
    "national identity",
    "شناختی کارڈ",
    "قومی شناختی",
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
        digits = raw.replace("-", "")
        valid = _structurally_valid(digits)

        if has_nearby_keyword(text, m.start(), m.end(), CONTEXT_KEYWORDS):
            confidence = Confidence.HIGH
        elif valid:
            confidence = Confidence.MEDIUM
        else:
            confidence = Confidence.LOW

        matches.append(
            Match(
                detector=NAME,
                text=raw,
                start=m.start(),
                end=m.end(),
                confidence=confidence,
                metadata={"structurally_valid": valid},
            )
        )
    return matches
