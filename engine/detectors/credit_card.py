import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "CREDIT_CARD"

# Real card numbers only ever appear in one of three shapes: fully compact
# (no separators), grouped in 4s ("4111 1111 1111 1111"), or Amex's 4-6-5
# grouping ("3782 822463 10005"). An earlier version allowed an optional
# space/dash between *every single digit*, which was meant to cover the
# grouped forms but actually matched far more than that: in a tab/space-
# separated table export, it happily bridged straight across unrelated
# columns whenever the combined digit/dash/space count landed in the 13-19
# range - e.g. a Record ID + a DOB + the start of a CNIC on the same row
# ("1 1971-02-02 30001") got read as one fake 14-digit card number, and
# separately, a CNIC's tail bridged into the next column's NTN the same way.
# Real reported case: caught by the user, not in testing. Restricting to
# these three realistic shapes fixes it - a table row would need four table
# columns of exactly 4 digits each, consecutively, to still coincidentally
# match, which is far rarer than "any two numeric-ish table cells sit next
# to each other."
_COMPACT = r"\d{13,19}"
_GROUPED_4S = r"\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{1,7}"
_AMEX = r"\d{4}[ -]\d{6}[ -]\d{5}"
PATTERN = re.compile(rf"\b(?:{_GROUPED_4S}|{_AMEX}|{_COMPACT})\b")

CONTEXT_KEYWORDS = [
    "card number",
    "credit card",
    "debit card",
    "cvv",
    "expiry",
    "visa",
    "mastercard",
    "amex",
    # Urdu-script for "credit card" / "debit card" / "card number" - all
    # three are common loanwords, routinely written in Urdu script as-is on
    # Pakistani bank statements/forms rather than translated.
    "کریڈٹ کارڈ",
    "ڈیبٹ کارڈ",
    "کارڈ نمبر",
]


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
