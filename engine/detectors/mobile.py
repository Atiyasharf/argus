import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "MOBILE_PK"

# 03XX-XXXXXXX / 03XX XXXXXXX / 03XXXXXXXXX, or the same with a +92 prefix
# (with an optional space after +92 too: "+92 3XX XXXXXXX").
# Uses a lookbehind instead of a leading \b: "+" is a non-word character, so
# \b never matches between a preceding space and "+" (non-word -> non-word
# has no boundary), which would silently drop every +92-prefixed number.
PATTERN = re.compile(r"(?<!\w)(?:\+92\s?|0)3(\d{2})[-\s]?\d{7}\b")

CONTEXT_KEYWORDS = ["mobile", "phone", "cell", "contact", "call", "whatsapp", "رابطہ"]

# PTA-issued cellular operator prefixes (03XX). Not exhaustive of every
# sub-range ever allocated, but covers the ranges in active use.
_VALID_PREFIX_RANGE = range(300, 350)


def _has_valid_operator_prefix(prefix_digits: str) -> bool:
    return int("3" + prefix_digits) in _VALID_PREFIX_RANGE


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        raw = m.group()
        valid = _has_valid_operator_prefix(m.group(1))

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
                metadata={"valid_operator_prefix": valid},
            )
        )
    return matches
