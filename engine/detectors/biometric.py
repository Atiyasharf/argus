import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "BIOMETRIC_DATA"

# There's no matchable *value* for biometric data the way there is for a
# CNIC or an IBAN - a fingerprint or a face scan is an image/template, never
# something that appears as text in a document. What this detector actually
# finds is a *mention* that biometric data was collected or is being
# discussed - e.g. a form's own text saying "fingerprints were captured", not
# the biometric data itself. That's a materially weaker signal than every
# other detector in this codebase, which is why it never exceeds Medium
# confidence (see confidence note below).
#
# The keyword list and the NADRA/SIM context requirement are grounded in
# Pakistan's real, large-scale biometric collection program: PTA's Multi
# Finger Biometric Verification System (MBVS, live since Dec 2022) requires
# 4-8 fingerprints per SIM issuance, matched against NADRA's own database (the
# same fingerprint data NADRA already holds from CNIC issuance); PTA has also
# proposed facial verification via NADRA's Pak ID app (2026) for SIM issuance.
_BIOMETRIC_KEYWORDS = [
    "fingerprint",
    "finger print",
    "thumb impression",
    "thumbprint",
    "biometric",
    "face scan",
    "facial recognition",
    "facial verification",
    "iris scan",
    "retina scan",
]
# Trailing "s?" on each keyword - plain \b...\b would miss the very common
# plural form ("Fingerprints were captured..."), since there's no word
# boundary between "fingerprint" and an immediately-following "s".
_BIOMETRIC_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(kw) for kw in _BIOMETRIC_KEYWORDS) + r")s?\b", re.IGNORECASE
)

# A bare "fingerprint" mention alone is even weaker (could be a crime novel,
# a movie review, an unrelated technical discussion) - this detector only
# reports a match when a NADRA/SIM/registration-style context word also
# appears nearby, grounding it in Pakistan's actual biometric-collection
# programs rather than any mention of the word "biometric" anywhere.
_CONTEXT_KEYWORDS = [
    "nadra",
    "sim",
    "registration",
    "verification",
    "pta",
    "kyc",
    "mbvs",
]


def detect(text: str) -> List[Match]:
    matches = []
    for m in _BIOMETRIC_PATTERN.finditer(text):
        if not has_nearby_keyword(text, m.start(), m.end(), _CONTEXT_KEYWORDS, window=80):
            continue
        matches.append(
            Match(
                detector=NAME,
                text=m.group(),
                start=m.start(),
                end=m.end(),
                confidence=Confidence.MEDIUM,
                metadata={"kind": "keyword-mention"},
            )
        )
    return matches
