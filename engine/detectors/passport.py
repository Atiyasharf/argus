import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "PASSPORT"

# Pakistani ordinary passport numbers: 2 letters + 7 digits (e.g. PA1234567) -
# "PA" is the ordinary-passport series confirmed via research; official and
# diplomatic passports may use other letter prefixes not covered here, same
# "not exhaustive" hedge as MOBILE_PK's operator-prefix ranges. Case-
# insensitive since, unlike IBAN's ISO-mandated uppercase, there's no
# equivalent formatting standard for how people casually type a passport
# number in prose.
PATTERN = re.compile(r"\bPA\d{7}\b", re.IGNORECASE)

CONTEXT_KEYWORDS = [
    "passport",
    "travel document",
    "mrz",
    "پاسپورٹ",
    # Urdu-script and Roman Urdu for "travel document".
    "سفری دستاویز",
    "safri dastavez",
]


def _structurally_plausible(digits: str) -> bool:
    """No publicly documented checksum for the plain 9-character passport
    number - the ICAO 9303 MRZ check digit applies to the machine-readable
    zone encoding, not how a passport number is normally written or quoted
    in prose, so there's nothing to validate independently of context. Same
    "bare digits are noisy" reasoning as NTN: this only filters an obviously
    fake, degenerate value, it isn't a real checksum.
    """
    return len(set(digits)) > 1


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        raw = m.group()
        digits = raw[2:]
        plausible = _structurally_plausible(digits)

        if has_nearby_keyword(text, m.start(), m.end(), CONTEXT_KEYWORDS):
            confidence = Confidence.HIGH
        elif plausible:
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
                metadata={"plausible": plausible},
            )
        )
    return matches
