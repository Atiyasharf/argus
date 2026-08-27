import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "EMAIL"

# RFC 5322 has no simple regex equivalent; this is the same practical subset
# every mainstream email-validation regex converges on - permissive on the
# local part, a real registrable-looking domain with a 2+ letter TLD.
PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

CONTEXT_KEYWORDS = [
    "email",
    "e-mail",
    "contact",
    "correspondence",
    # Urdu-script for "email" - a loanword, routinely written in Urdu script
    # as-is rather than translated.
    "ای میل",
]


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        raw = m.group()
        confidence = (
            Confidence.HIGH
            if has_nearby_keyword(text, m.start(), m.end(), CONTEXT_KEYWORDS)
            else Confidence.MEDIUM
        )
        matches.append(
            Match(
                detector=NAME,
                text=raw,
                start=m.start(),
                end=m.end(),
                confidence=confidence,
                metadata={},
            )
        )
    return matches
