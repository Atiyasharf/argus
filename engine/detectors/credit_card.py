import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "CREDIT_CARD"

# 13-19 digits (the real range across issuers - 13 for some old Visa cards,
# 15 for Amex, 16 for most, up to 19 for some), with an optional single space
# or dash allowed between any two digits so both the printed-grouping form
# ("4111 1111 1111 1111") and the compact form match the same pattern.
PATTERN = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")

CONTEXT_KEYWORDS = ["card number", "credit card", "debit card", "cvv", "expiry", "visa", "mastercard", "amex"]


def luhn_valid(digits: str) -> bool:
    """The real algorithm every card issuer's number is built to satisfy
    (ISO/IEC 7812) - same role as IBAN's mod-97 or CNIC/NTN's checksums."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        raw = m.group()
        digits = re.sub(r"[ -]", "", raw)
        if not (13 <= len(digits) <= 19):
            continue
        valid = luhn_valid(digits)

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
                metadata={"luhn_valid": valid},
            )
        )
    return matches
