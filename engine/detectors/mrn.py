import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "MRN"

# No national standard exists for medical record numbers in Pakistan - unlike
# CNIC (NADRA), IBAN (ISO 13616), or mobile numbers (PTA ranges), every
# hospital assigns its own scheme, so there's no format to validate
# independently of a label. Matching therefore *requires* an explicit label
# right next to the value - a bare number alone is never enough signal.
_LABEL = (
    r"(?:MRN|MR\s*#|MR\s*No\.?|Medical\s+Record\s+(?:Number|No\.?)|"
    r"Patient\s+(?:ID|Number|No\.?)|"
    # Urdu-script and Roman Urdu for "medical record number" / "patient number".
    r"میڈیکل\s+ریکارڈ\s+نمبر|مریض\s+نمبر|Mareez\s+(?:Number|No\.?|ID))"
)
PATTERN = re.compile(rf"\b{_LABEL}\s*[:#\-]?\s*([A-Za-z0-9][A-Za-z0-9\-]{{2,14}})\b", re.IGNORECASE)

# Fuller labels ("Patient ID", "Medical Record Number") already contain one of
# these and so self-satisfy High confidence; the terser "MRN"/"MR#" forms need
# a second, independent nearby keyword to reach High.
CONTEXT_KEYWORDS = [
    "patient",
    "hospital",
    "medical record",
    "admission",
    "ward",
    "diagnosis",
    "clinic",
    # Urdu-script and Roman Urdu equivalents.
    "مریض",
    "ہسپتال",
    "داخلہ",
    "تشخیص",
    "mareez",
    "dakhla",
    "tashkhees",
]


def _id_plausible(value: str) -> bool:
    """Not a real checksum (none exists) - just filters obvious junk: too few
    digits to be a real record number, or a degenerate repeated value."""
    digits = re.sub(r"[^0-9]", "", value)
    if len(digits) < 3:
        return False
    if len(set(value)) == 1:
        return False
    return True


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        value = m.group(1)
        start, end = m.start(1), m.end(1)
        plausible = _id_plausible(value)

        if has_nearby_keyword(text, start, end, CONTEXT_KEYWORDS):
            confidence = Confidence.HIGH
        elif plausible:
            confidence = Confidence.MEDIUM
        else:
            confidence = Confidence.LOW

        matches.append(
            Match(
                detector=NAME,
                text=value,
                start=start,
                end=end,
                confidence=confidence,
                metadata={"plausible": plausible},
            )
        )
    return matches
