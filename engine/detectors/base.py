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


# Shared stopping point for every "Label: <free-text value>" capture in this
# package (identity_combo.py, biometric.py's labeled path, mentions.py's
# Bucket C) - a non-greedy value capture needs to know where the *next*
# field starts, or it keeps consuming text until end-of-line regardless of
# what's actually in between.
#
# Two iterations before this one, both real bugs, not hypothetical:
# v1 only recognized a SINGLE capitalized word before the colon
# ("Address:", "Card:") - real labels are routinely multi-word ("Date of
# Birth:", "Biometric Test Value:"), which weren't recognized as a boundary
# at all, so a value capture ran straight through them into whatever field
# came next (this is what let a `NAME_ADDRESS_COMBO` match swallow an
# unrelated `CREDIT_CARD` value on a real single-line record, silently
# suppressing the real credit-card match underneath it).
# v2 fixed that by accepting any short letters-and-spaces phrase ending in a
# colon after *any* amount of whitespace - but that over-corrected: on a
# synthesized tabular row (engine/detectors/__init__.py's column-header
# synthesis), ordinary VALUE words immediately before a real next label
# ("... template  Biometric Test Value: ...") looked just as label-shaped
# as the real label, so the capture stopped one word too early
# ("Fictional biometric" instead of "Fictional biometric template").
# This version only treats something as the next label if it's separated
# from the current value by *either* a comma (the natural separator in a
# same-line "Label: v1, Label2: v2" record) *or* 2+ consecutive whitespace
# characters - deliberately not a single bare space, since that's how
# ordinary words within one value are separated, but IS exactly the
# separator the column-header synthesis itself inserts between fields
# ("  ".join(...)). A single space alone no longer stops a capture; real
# same-line records almost always have a comma there anyway.
#
# The two branches deliberately aren't symmetric. The comma branch only
# accepts a SINGLE bare word directly against the colon ("Card:", "Email:")
# - real address/name values routinely contain internal commas ("House 1,
# Street 2, Islamabad"), and a multi-word allowance there hit the same
# problem as v2 all over again: the last comma-separated word or two of a
# genuine value ("Street 2, Islamabad  CNIC:") looked exactly like a short
# label, truncating the capture one segment early. Multi-word labels are
# only trusted after the double-space separator, which - unlike a comma -
# essentially never occurs naturally inside a value.
# `[^\W\d_]` rather than `[A-Za-z]` - "any Unicode letter" (word char minus
# digit minus underscore), so an Urdu-script next label (e.g. "پتہ:" right
# after a Urdu "نام:" value) is recognized as a boundary the same way an
# English one is, without changing behavior for pure-ASCII text: every
# A-Za-z character is itself a Unicode letter, so this matches a strict
# superset of what the old class matched. The second alternative's tail needs
# `(?:[^\W\d_]| )` rather than a single negated class - `[A-Za-z ]` in the
# original was a *positive* list allowing letters AND spaces (for multi-word
# labels like "Biometric Test Value"); naively porting that to
# `[^\W\d_ ]` would instead *exclude* space, the opposite of what's needed.
NEXT_LABELED_FIELD_BOUNDARY = (
    r"(?=,\s*[^\W\d_]{2,24}:|\s{2,}[^\W\d_](?:[^\W\d_]| ){1,30}:|[\n\r]|$)"
)
