import re
from datetime import date
from typing import List, Optional, Tuple

from .base import Confidence, Match

NAME = "DOB"

# No format is uniquely "date of birth" - the same DD-MM-YYYY string could be
# an issue date, an expiry date, a transaction date, anything. Unlike CNIC/
# IBAN/NTN, there's no independent way to tell a birth date from any other
# date by shape alone, so - same reasoning as MRN - a date only becomes a
# match at all when an explicit label sits next to it. A bare date with no
# label is never enough signal and is not reported.
_LABEL = (
    r"(?:D\.?O\.?B\.?|Date\s+of\s+Birth|Birth\s*Date|Born(?:\s+on)?|"
    # Urdu-script "tareekh e paidaish" (date of birth), plus its Roman Urdu
    # transliteration - a Latin-script rendering of the same phrase, common in
    # texted/typed prose since Urdu speakers frequently type Roman rather than
    # switching to a native keyboard. "e" is an optional connector (تاریخِ vs
    # تاریخ), matching both with or without the izafat.
    r"تاریخ\s*پیدائش|Tareekh?\s*e?\s*Paidaish)"
)

_MONTH_NAMES = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
)
_MONTH_INDEX = {
    name: i + 1
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ]
    )
    for name in names
}

# Three date shapes, each with its own capture layout - tried in this order
# after the label. Numeric DD-MM-YYYY/DD/MM/YYYY/DD.MM.YYYY is by far the most
# common on Pakistani forms; ISO YYYY-MM-DD covers digital/database exports;
# "15 August 1990" and "August 15, 1990" cover English prose.
_NUMERIC = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b")
_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DAY_MONTH_NAME = re.compile(rf"\b(\d{{1,2}})\s+({_MONTH_NAMES})\.?\s+(\d{{4}})\b", re.IGNORECASE)
_MONTH_NAME_DAY = re.compile(rf"\b({_MONTH_NAMES})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.IGNORECASE)

_LABEL_PATTERN = re.compile(_LABEL, re.IGNORECASE)


def _valid_date(day: int, month: int, year: int) -> bool:
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def _plausible_birth_year(year: int) -> bool:
    """A calendar-valid date with a year outside a plausible human lifespan
    (e.g. year 1850, or a future year from an OCR/typo digit swap) is far
    more likely a data-entry error or a misidentified date than a real DOB."""
    return 1900 <= year <= date.today().year


def _find_date_near(text: str, label_end: int, window: int = 20) -> Optional[Tuple[int, int, int, int, int]]:
    """Looks for a date pattern starting shortly after a label. Returns
    (start, end, day, month, year) for the first shape that matches, or None."""
    segment_start = label_end
    segment_end = min(len(text), label_end + window + 20)
    segment = text[segment_start:segment_end]

    for pattern, order in (
        (_NUMERIC, "dmy"),
        (_ISO, "ymd"),
        (_DAY_MONTH_NAME, "d_name_y"),
        (_MONTH_NAME_DAY, "name_d_y"),
    ):
        m = pattern.search(segment)
        if m is None or m.start() > window:
            continue
        if order == "dmy":
            day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        elif order == "ymd":
            year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        elif order == "d_name_y":
            day = int(m.group(1))
            month = _MONTH_INDEX[m.group(2)[:3].lower()]
            year = int(m.group(3))
        else:
            month = _MONTH_INDEX[m.group(1)[:3].lower()]
            day = int(m.group(2))
            year = int(m.group(3))
        return segment_start + m.start(), segment_start + m.end(), day, month, year
    return None


def detect(text: str) -> List[Match]:
    matches = []
    for label_m in _LABEL_PATTERN.finditer(text):
        found = _find_date_near(text, label_m.end())
        if found is None:
            continue
        start, end, day, month, year = found
        valid = _valid_date(day, month, year)
        plausible = valid and _plausible_birth_year(year)

        # An explicit DOB label is already required to match at all (see the
        # module comment), so - same as MRN's fuller labels - that alone is
        # strong signal; a calendar-valid date in a plausible human lifespan
        # reaches High on its own. A valid date with an implausible year
        # (e.g. 1850, or a future year - likely an OCR/typo digit swap) drops
        # to Medium; a calendar-invalid date (e.g. day 32) drops to Low
        # rather than being silently dropped, the same "still surface it,
        # just less confidently" choice MRN/PASSPORT make for implausible
        # values.
        if plausible:
            confidence = Confidence.HIGH
        elif valid:
            confidence = Confidence.MEDIUM
        else:
            confidence = Confidence.LOW

        matches.append(
            Match(
                detector=NAME,
                text=text[start:end],
                start=start,
                end=end,
                confidence=confidence,
                metadata={"valid_calendar_date": valid, "plausible_birth_year": plausible},
            )
        )
    return matches
