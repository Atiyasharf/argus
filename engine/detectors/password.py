import re
from typing import List

from .base import Confidence, Match

NAME = "PASSWORD"

# Like MRN, a password has no independent format to validate - it's just
# "whatever string sits after a password-like label." Matching therefore
# requires the label; a bare string alone is never enough signal.
#
# پاس ورڈ is Urdu script for the same loanword ("password") - common on
# Pakistani banking/telecom forms; رمز (romz) is the older, more classical
# Urdu word for "code/cipher", still seen on some official Urdu-language forms.
_LABEL = r"(?:Password|Pwd|Passwd|Pass(?:code)?|PIN|پاس\s*ورڈ|رمز)"
PATTERN = re.compile(rf"\b{_LABEL}\s*[:=]\s*(\S{{3,64}})", re.IGNORECASE)

_PLACEHOLDER_VALUES = {"n/a", "na", "none", "todo", "xxxx", "xxxxxxxx", "********", "changeme", "unknown"}


def _looks_real(value: str) -> bool:
    stripped = value.strip("'\"")
    if stripped.lower() in _PLACEHOLDER_VALUES:
        return False
    if len(set(stripped)) == 1:
        return False
    return len(stripped) >= 4


def detect(text: str) -> List[Match]:
    matches = []
    for m in PATTERN.finditer(text):
        value = m.group(1)
        start, end = m.start(1), m.end(1)
        real = _looks_real(value)

        matches.append(
            Match(
                detector=NAME,
                text=value,
                start=start,
                end=end,
                confidence=Confidence.MEDIUM if real else Confidence.LOW,
                metadata={"looks_real": real},
            )
        )
    return matches
