import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "MOBILE_PK"

# 03XX-XXXXXXX / 03XX XXXXXXX / 03XXXXXXXXX, or the same with a +92 or 0092
# prefix (with an optional space after the country-code prefix too: "+92 3XX
# XXXXXXX" / "0092 3XX XXXXXXX") - 0092 is the "00 + country code" manual
# dialing form, the standard alternative to "+" where a literal plus isn't
# available (older phone systems, some regions/manual data entry). The
# trailing 7 digits can also be split 3+4 with an independent optional
# separator of their own ("0300 123 4567") - an alternative grouping
# convention alongside the plain 7-digit-block form, same total digit count
# either way.
# Uses a lookbehind instead of a leading \b: "+" is a non-word character, so
# \b never matches between a preceding space and "+" (non-word -> non-word
# has no boundary), which would silently drop every +92-prefixed number.
PATTERN = re.compile(r"(?<!\w)(?:\+92\s?|0092\s?|0)3(\d{2})[-\s]?\d{3}[-\s]?\d{4}\b")

CONTEXT_KEYWORDS = [
    "mobile",
    "phone",
    "cell",
    "contact",
    "call",
    "whatsapp",
    "رابطہ",
    # Urdu-script and Roman Urdu for "mobile number" / "contact number".
    "موبائل نمبر",
    "فون نمبر",
    "rabta number",
]

# PTA-issued cellular operator prefixes (03XX), as several disjoint blocks
# rather than one contiguous range: 300-349 is the long-established
# allocation (Jazz, Zong, Ufone, Telenor); 350-359 and 370-379 cover newer
# allocations confirmed active (SCOM's 0350/0355, and 0370-0379 which
# secondary sources attribute inconsistently to Zong vs. Onic but agree is
# real and in use). Not exhaustive - PTA keeps allocating new blocks, and a
# gap here (e.g. 360-369, 380-399) only costs a real number Medium instead of
# Low confidence absent context, not a missed detection - the regex above
# still matches any 03XX shape regardless of this check.
_VALID_PREFIX_RANGES = [range(300, 350), range(350, 360), range(370, 380)]


def _has_valid_operator_prefix(prefix_digits: str) -> bool:
    value = int("3" + prefix_digits)
    return any(value in r for r in _VALID_PREFIX_RANGES)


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
