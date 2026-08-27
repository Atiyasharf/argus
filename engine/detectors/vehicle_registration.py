import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "VEHICLE_REGISTRATION"

# Pakistani plates are issued provincially (excise & taxation departments),
# not under one national format - but they converge on the same practical
# shape: a 2-3 letter district/series code followed by up to 4 digits, e.g.
# "LEA-1234" (Lahore), "KHI 786" (Karachi). The *embossed plate's* own random
# serial letters conventionally avoid I/O/U (to prevent confusion with
# 1/0/V), but that's a manufacturing detail - the common informal city-code
# abbreviations people actually type in text/documents ("KHI" for Karachi)
# routinely include those letters, so this pattern doesn't exclude them; it
# would only cost real matches for no real precision gain. This shape alone
# is far too generic to match without context - it looks like countless
# invoice/reference/model numbers - so, like MRN, a nearby vehicle-related
# keyword is required to match at all.
PATTERN = re.compile(r"\b([A-Z]{2,3})[-\s]?(\d{1,4})\b")

CONTEXT_KEYWORDS = [
    "vehicle",
    "registration",
    "number plate",
    "regd no",
    "reg no",
    "reg. no",
    "car no",
    "plate no",
    "vehicle no",
    # Urdu-script and Roman Urdu for "vehicle" / "number plate" / "registration number".
    "گاڑی",
    "نمبر پلیٹ",
    "رجسٹریشن نمبر",
    "gari number",
]


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        if not has_nearby_keyword(text, m.start(), m.end(), CONTEXT_KEYWORDS, window=60):
            continue
        matches.append(
            Match(
                detector=NAME,
                text=m.group(),
                start=m.start(),
                end=m.end(),
                confidence=Confidence.MEDIUM,
                metadata={},
            )
        )
    return matches
