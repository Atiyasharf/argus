import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "IBAN_PK"

# Compact (PK36SCBL0000001123456702) or the standard print format, grouped in
# 4s (PK36 SCBL 0000 0011 2345 6702) - the ISO print convention real bank
# statements/documents actually use. mod97_checksum_valid already stripped
# spaces defensively before this pattern ever let a spaced IBAN through it.
PATTERN = re.compile(r"\bPK\d{2}\s?[A-Z]{4}(?:\s?\d{4}){4}\b")

CONTEXT_KEYWORDS = [
    "iban",
    "account number",
    "bank account",
    "swift",
    "beneficiary",
    # Urdu-script and Roman Urdu for "account number" / "bank account" -
    # کھاتہ (khata) and اکاؤنٹ (account, a common loanword) are both in
    # everyday use on Pakistani bank forms.
    "اکاؤنٹ نمبر",
    "بینک اکاؤنٹ",
    "کھاتہ نمبر",
    "khata number",
    "bank khata",
]


def mod97_checksum_valid(iban: str) -> bool:
    """ISO 13616 mod-97 check: rearrange, letters -> numbers (A=10..Z=35), result mod 97 == 1."""
    iban = iban.replace(" ", "").upper()
    rearranged = iban[4:] + iban[:4]
    remainder = 0
    for ch in rearranged:
        value = int(ch, 36)  # '0'-'9' -> 0-9, 'A'-'Z' -> 10-35
        for digit_char in str(value):
            remainder = (remainder * 10 + int(digit_char)) % 97
    return remainder == 1


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        raw = m.group()
        valid = mod97_checksum_valid(raw)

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
                metadata={"checksum_valid": valid},
            )
        )
    return matches
