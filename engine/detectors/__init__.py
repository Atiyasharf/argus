from typing import List

from . import cnic, iban_pk, mobile, mrn, ntn
from .base import Match

DETECTORS = [cnic, iban_pk, ntn, mobile, mrn]


def detect_all(text: str) -> List[Match]:
    matches: List[Match] = []
    for module in DETECTORS:
        matches.extend(module.detect(text))
    return sorted(matches, key=lambda m: m.start)
