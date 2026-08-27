import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "GPS_COORDINATES"

# A decimal-degree lat,long pair - by far the most common way coordinates
# appear in text/exports (e.g. "31.5204, 74.3587" for Lahore). Degrees-
# minutes-seconds ("31°31'14\"N") is a different, much rarer-in-plain-text
# format and isn't covered here.
PATTERN = re.compile(r"\b(-?\d{1,2}\.\d{3,8}),\s*(-?\d{1,3}\.\d{3,8})\b")

CONTEXT_KEYWORDS = [
    "gps",
    "coordinates",
    "location",
    "lat",
    "long",
    "latitude",
    "longitude",
    # Urdu-script and Roman Urdu for "location".
    "مقام",
    "muqam",
]


def _valid_pair(lat: float, lon: float) -> bool:
    return -90 <= lat <= 90 and -180 <= lon <= 180


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        lat, lon = float(m.group(1)), float(m.group(2))
        if not _valid_pair(lat, lon):
            continue

        # (0, 0) is "Null Island" - a placeholder/default value in countless
        # systems, essentially never a real location someone was standing at.
        degenerate = lat == 0 and lon == 0

        if degenerate:
            confidence = Confidence.LOW
        elif has_nearby_keyword(text, m.start(), m.end(), CONTEXT_KEYWORDS):
            confidence = Confidence.HIGH
        else:
            confidence = Confidence.MEDIUM

        matches.append(
            Match(
                detector=NAME,
                text=m.group(),
                start=m.start(),
                end=m.end(),
                confidence=confidence,
                metadata={"degenerate": degenerate},
            )
        )
    return matches
