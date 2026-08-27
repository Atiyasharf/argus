import re
from typing import Dict, List, Sequence

from .base import NEXT_LABELED_FIELD_BOUNDARY, Confidence, Match

# ============================================================================
# READ THIS BEFORE ADDING TO OR RELYING ON ANYTHING IN THIS FILE
#
# Every other detector in this package (CNIC, IBAN_PK, NTN, ...) extracts a
# specific, independently-checkable VALUE - a number with a shape, sometimes
# a checksum. The categories below have no such value: "this document
# discusses a patient's diagnosis" or "this document mentions someone's
# religion" isn't a string with a format, it's a *topic*, and reliably
# recognizing a topic from free text is a document-classification/NLP
# problem, not a regex problem. This module does NOT solve that problem - it
# does the much cruder thing a regex actually can do: flag when a
# *distinctive keyword or phrase* associated with the topic appears. That is
# real signal, but it is categorically weaker than every other detector here,
# which is why every match from this module is capped at Low confidence
# (Medium for the label-anchored special-category attributes below, since an
# explicit "Religion:"-style label is somewhat stronger evidence than a bare
# phrase) and never validated against a real format.
#
# Built at the user's explicit request after being told directly this
# approach would be unreliable (see the conversation this shipped in) -
# treat every match from this module as a hint worth a human's attention,
# never as a confirmed finding.
# ============================================================================


# ---------------------------------------------------------------- Bucket B:
# document/content categories. Multi-word, reasonably distinctive phrases -
# deliberately avoiding single common words, which would fire constantly on
# unrelated text (e.g. matching the bare word "contract" would flag any
# sentence using the ordinary English word, not just legal documents).
# Each category's list ends with a couple of Urdu-script phrases plus their
# Roman Urdu (Latin-script) transliteration - same density as the English
# phrases above them, not an exhaustive translation, following the same
# "distinctive phrase, not a single common word" rule the English list uses.
_CONTENT_CATEGORIES: Dict[str, Sequence[str]] = {
    "TRANSACTION_RECORD": [
        "transaction id",
        "transaction record",
        "wire transfer",
        "fund transfer",
        "transaction history",
        "payment reference",
        "لین دین کا ریکارڈ",
        "رقم کی منتقلی",
        "len den ka record",
        "raqam ki muntaqli",
    ],
    "PATIENT_RECORD": [
        "diagnosed with",
        "patient record",
        "medical history",
        "clinical notes",
        "chief complaint",
        "مریض کا ریکارڈ",
        "طبی تاریخ",
        "mareez ka record",
        "tibbi tareekh",
    ],
    "PRESCRIPTION_LAB_RESULT": [
        "prescription",
        "prescribed dosage",
        "lab result",
        "laboratory result",
        "test result",
        "نسخہ",
        "لیبارٹری رپورٹ",
        "nuskha",
        "lab report",
    ],
    "INSURANCE_DETAILS": [
        "insurance policy",
        "policy number",
        "health insurance",
        "insurance claim",
        "sum insured",
        "بیمہ پالیسی",
        "بیمہ کا دعوی",
        "bema policy",
        "bema ka dawa",
    ],
    "CDR": [
        "call detail record",
        "call log",
        "call duration",
        "calling number",
        "called number",
        "کال کی تفصیل",
        "کال لاگ",
        "call ki tafseel",
    ],
    "CHAT_CONTENT": [
        "chat log",
        "chat history",
        "message thread",
        "conversation transcript",
        "بات چیت کی تاریخ",
        "پیغامات",
        "baat cheet history",
        "paighamat",
    ],
    "COURT_RECORD": [
        "court order",
        "case number",
        "fir no",
        "plaintiff",
        "defendant",
        "hearing date",
        "عدالتی حکم",
        "مقدمہ نمبر",
        "adalati hukum",
        "muqadma number",
    ],
    "EMPLOYEE_RECORD": [
        "employee id",
        "employee record",
        "personnel file",
        "employment contract",
        "ملازم کا ریکارڈ",
        "ملازمت کا معاہدہ",
        "mulazim ka record",
        "mulazmat ka muahida",
    ],
    "PERFORMANCE_REVIEW": [
        "performance review",
        "performance appraisal",
        "annual review",
        "performance rating",
        "کارکردگی کا جائزہ",
        "karkardagi ka jaiza",
    ],
    "CONTRACT": [
        "this agreement",
        "non-disclosure agreement",
        "party of the first part",
        "witnesseth",
        "یہ معاہدہ",
        "معاہدہ رازداری",
        "ye muahida",
    ],
    "TRADE_SECRET": [
        "trade secret",
        "proprietary and confidential",
        "confidential and proprietary",
        "تجارتی راز",
        "tijarati raaz",
    ],
    "MNA_DOCUMENT": [
        "merger agreement",
        "acquisition agreement",
        "due diligence",
        "letter of intent",
        "definitive agreement",
        "انضمام کا معاہدہ",
        "inzamam ka muahida",
    ],
}

# ------------------------------------------------------- Bucket C: GDPR-style
# "special category" attributes. Deliberately NOT bare keyword matching -
# unlike Bucket B's phrases, the natural vocabulary for these (group names,
# religions, orientations) consists of ordinary words used constantly in
# completely unrelated, harmless contexts ("Punjabi cuisine", "the gay rights
# movement in the news", "a Muslim-majority country") - matching those words
# anywhere would misfire constantly and is exactly the kind of crude,
# unreliable behavior flagged as a concern before building this. Instead,
# these only match an EXPLICIT LABELED FIELD (the way MRN/PASSWORD/DOB
# require a label before matching at all) - a form or record that actually
# states "Religion: ..." / "Ethnicity: ..." / etc. This is far more limited
# (free-text mentions are never caught) but far less likely to misfire.
# Each entry: the English label(s), then its Urdu-script label, then its
# Roman Urdu transliteration - same three-way pattern used throughout this
# codebase's other labeled-field detectors (DOB, MRN, NAME_ADDRESS_COMBO).
_SPECIAL_CATEGORY_LABELS: Dict[str, str] = {
    "RELIGION": r"Religion(?:\s*/\s*Faith)?|مذہب|Mazhab",
    "POLITICAL_AFFILIATION": r"Political\s+(?:Affiliation|Party)|سیاسی\s*وابستگی|Siyasi\s*Wabastagi",
    "ETHNICITY": r"Ethnicity|Caste|ذات|برادری|Zaat|Biradari",
    "SEXUAL_ORIENTATION": r"Sexual\s+Orientation|جنسی\s*رجحان|Jinsi\s*Rujhan",
    "CRIMINAL_RECORD": r"Criminal\s+Record|Prior\s+Convictions?|مجرمانہ\s*ریکارڈ|Mujrimana\s*Record",
}

_CONTENT_PATTERNS = {
    name: re.compile(r"\b(?:" + "|".join(re.escape(p) for p in phrases) + r")\b", re.IGNORECASE)
    for name, phrases in _CONTENT_CATEGORIES.items()
}
_LABEL_PATTERNS = {
    name: re.compile(
        rf"\b(?:{label})\s*[:\-]\s*(\S[^\n\r]{{0,49}}?){NEXT_LABELED_FIELD_BOUNDARY}", re.IGNORECASE
    )
    for name, label in _SPECIAL_CATEGORY_LABELS.items()
}

_BLANK_VALUES = {"n/a", "na", "none", "unknown", "-", "prefer not to say"}


def detect_content_categories(text: str) -> List[Match]:
    """Bucket B only - see the module comment above."""
    matches: List[Match] = []
    for name, pattern in _CONTENT_PATTERNS.items():
        for m in pattern.finditer(text):
            matches.append(
                Match(
                    detector=name,
                    text=m.group(),
                    start=m.start(),
                    end=m.end(),
                    confidence=Confidence.LOW,
                    metadata={"kind": "keyword-mention"},
                )
            )
    return matches


def detect_special_category_labels(text: str) -> List[Match]:
    """Bucket C only - see the module comment above. Exposed separately (not
    just inlined into `detect`) so `engine/detectors/__init__.py` can re-run
    *only* this label-anchored half against synthesized column-header text
    for tabular input - re-running Bucket B's phrase-anywhere matching there
    too would risk duplicate low-confidence mentions for no benefit, since it
    was never label-dependent in the first place."""
    matches: List[Match] = []
    for name, pattern in _LABEL_PATTERNS.items():
        for m in pattern.finditer(text):
            value = m.group(1).strip()
            if value.lower() in _BLANK_VALUES:
                continue
            matches.append(
                Match(
                    detector=name,
                    text=value,
                    start=m.start(1),
                    end=m.end(1),
                    confidence=Confidence.MEDIUM,
                    metadata={"kind": "labeled-field"},
                )
            )
    return matches


def detect(text: str) -> List[Match]:
    return detect_content_categories(text) + detect_special_category_labels(text)
