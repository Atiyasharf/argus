import re
from typing import List

from .base import NEXT_LABELED_FIELD_BOUNDARY, Confidence, Match, has_nearby_keyword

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
    # Urdu-script and Roman Urdu equivalents.
    "انگوٹھے کا نشان",
    "بایومیٹرک",
    "چہرے کی شناخت",
    "angoothe ka nishan",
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
    # Urdu-script and Roman Urdu equivalents.
    "نادرا",
    "تصدیق",
    "رجسٹریشن",
    "tasdeeq",
]

# An explicit field label ("Biometric Data Type: ...") is its own strong
# signal, independent of the NADRA/SIM keyword-mention path above - the same
# reasoning as MRN's fuller labels self-satisfying High confidence. This is
# what a record/spreadsheet actually storing biometric data (a template ID,
# a capture type, ...) looks like, as opposed to prose merely *mentioning*
# that biometric data exists somewhere.
_LABEL_PATTERN = re.compile(
    rf"\b(?:Biometric\s+(?:Data(?:\s+Type)?|Type|Information|Info|Test\s+Value)|"
    rf"بایومیٹرک\s*(?:ڈیٹا|معلومات)?)\s*[:\-]\s*"
    rf"(\S[^\n\r]{{0,79}}?){NEXT_LABELED_FIELD_BOUNDARY}",
    re.IGNORECASE,
)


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

    for m in _LABEL_PATTERN.finditer(text):
        value = m.group(1).strip()
        if not value or value.lower() in {"n/a", "na", "none", "unknown"}:
            continue
        matches.append(
            Match(
                detector=NAME,
                text=value,
                start=m.start(1),
                end=m.end(1),
                confidence=Confidence.HIGH,
                metadata={"kind": "labeled-field"},
            )
        )
    return matches
