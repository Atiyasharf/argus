from typing import List

from . import cnic, iban_pk, mobile, ntn
from .base import Match

DETECTORS = [cnic, iban_pk, ntn, mobile]


def detect_all(text: str) -> List[Match]:
    matches: List[Match] = []
    for module in DETECTORS:
        matches.extend(module.detect(text))
    return sorted(matches, key=lambda m: m.start)
