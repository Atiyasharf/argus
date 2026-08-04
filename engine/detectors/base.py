from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Iterable


class Confidence(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class Match:
    detector: str
    text: str
    start: int
    end: int
    confidence: Confidence
    metadata: Dict[str, Any] = field(default_factory=dict)


def has_nearby_keyword(text: str, start: int, end: int, keywords: Iterable[str], window: int = 40) -> bool:
    """Case-insensitive check for any keyword within `window` chars before/after the match span."""
    lo = max(0, start - window)
    hi = min(len(text), end + window)
    context = text[lo:hi].lower()
    return any(keyword.lower() in context for keyword in keywords)
