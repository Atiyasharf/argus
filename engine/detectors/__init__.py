from typing import List, Optional

from . import (
    api_key,
    biometric,
    cnic,
    credit_card,
    custom,
    dob,
    email,
    gps_coordinates,
    iban_pk,
    identity_combo,
    ip_address,
    mentions,
    mobile,
    mrn,
    ntn,
    passport,
    password,
    vehicle_registration,
)
from .base import Confidence, Match

DETECTORS = [
    cnic,
    iban_pk,
    ntn,
    mobile,
    mrn,
    passport,
    dob,
    identity_combo,
    biometric,
    credit_card,
    email,
    ip_address,
    gps_coordinates,
    api_key,
    password,
    vehicle_registration,
    mentions,
]

# Detectors with a label-anchored matching path (DOB, MRN, PASSWORD,
# NAME_ADDRESS_COMBO always; BIOMETRIC_DATA has a labeled-field path
# *alongside* its keyword-mention one - see each module's own comment for
# why). Every other detector either has an independent format (CNIC,
# IBAN_PK, ...) or matches phrases anywhere (mentions.py's Bucket B) -
# neither needs the column-header synthesis below, and re-running them
# against it would just duplicate matches already found in the real text.
_LABEL_ANCHORED_MODULES = [dob, mrn, password, identity_combo, biometric]

_CONFIDENCE_RANK = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}

# A spreadsheet/table row's *value* cell is rarely textually near its own
# *column header* - the header is on row 1, the value is on some later row,
# often hundreds of characters away once every other column in between is
# accounted for. Every label-anchored detector above requires the label
# immediately next to the value, so on genuinely tabular input (a real,
# reported case: a wide table with "Date of Birth"/"Full Name + Address"/
# "Biometric Data Type" columns) they silently found nothing, even though
# the data was right there. This doesn't extract structure from the file
# itself (connectors already flatten everything to one text blob, uniformly,
# before any detector ever runs) - it's a text-level heuristic: if the first
# line of the text splits into 2+ tab-separated (or, failing that, comma-
# separated) cells, and every following non-blank line splits into exactly
# the same number of cells, treat the first line as column headers and
# resynthesize each data row as "Header1: value1  Header2: value2  ..." -
# exactly the label-adjacent shape these detectors already understand.
_TABLE_DELIMITERS = ("\t", ",")


def _synthesize_column_labeled_rows(text: str) -> Optional[str]:
    lines = [line for line in text.split("\n") if line.strip()]
    if len(lines) < 2:
        return None

    for delimiter in _TABLE_DELIMITERS:
        headers = [cell.strip() for cell in lines[0].split(delimiter)]
        if len(headers) < 2 or not all(headers):
            continue

        rows = []
        consistent = True
        for line in lines[1:]:
            cells = line.split(delimiter)
            if len(cells) != len(headers):
                consistent = False
                break
            pairs = [f"{h}: {v.strip()}" for h, v in zip(headers, cells) if v.strip()]
            if pairs:
                rows.append("  ".join(pairs))

        if consistent and rows:
            return "\n".join(rows)

    return None


def _shift(match: Match, offset: int) -> Match:
    return Match(
        detector=match.detector,
        text=match.text,
        start=match.start + offset,
        end=match.end + offset,
        confidence=match.confidence,
        metadata=match.metadata,
    )


def _is_outclassed(match: Match, others: List[Match]) -> bool:
    """True if a *different* detector's match fully contains this one and:
    - is strictly more confident (for any containing span, including an
      identical one), or
    - is at least as confident AND the containing span is strictly larger.

    The second clause matters in practice: a keyword meant for an unrelated
    *nearby* field can land inside another match's own context-keyword window
    and push it to the same confidence as the match containing it - e.g. in
    "CNIC: 30001-1000001-2 NTN: 1000001-1", the literal "NTN:" label for the
    second field falls within 40 chars of the CNIC's tail (which NTN's own
    bare-digit pattern also matches), pushing that incidental match to High -
    the same as the CNIC's own High confidence. A strict "must be more
    confident" rule would let that tie survive as a second, spurious entry.
    But two matches for the *exact same span* at equal confidence are treated
    differently on purpose: that's two detectors independently agreeing on
    the exact same text, which deserves to be shown, not silently dropped -
    so equal-confidence-suppression only applies when the containing span is
    strictly bigger, i.e. one detector is explaining substantially more text
    than the other, not just confirming the identical claim."""
    match_rank = _CONFIDENCE_RANK[match.confidence]
    for other in others:
        if other.detector == match.detector:
            continue
        if not (other.start <= match.start and match.end <= other.end):
            continue
        other_rank = _CONFIDENCE_RANK[other.confidence]
        strictly_larger_span = (other.start, other.end) != (match.start, match.end)
        if other_rank > match_rank or (other_rank >= match_rank and strictly_larger_span):
            return True
    return False


def detect_all(text: str, custom_patterns: Optional[List["custom.CustomPatternDef"]] = None) -> List[Match]:
    matches: List[Match] = []
    for module in DETECTORS:
        matches.extend(module.detect(text))

    # User-defined patterns (see engine/detectors/custom.py) - passed in
    # rather than hardcoded in DETECTORS because they come from the
    # database, per-installation, not from code shipped with Argus. Runs on
    # the real text only, same as every format-based built-in detector
    # (CNIC, IBAN_PK, ...) - a custom pattern is just a regex, no label
    # requirement, so it doesn't need the tabular column-header synthesis
    # below (that's only for the label-anchored detectors).
    if custom_patterns:
        matches.extend(custom.detect_custom(text, custom_patterns))

    # Containment-suppression runs on the real-text pass ONLY, before any
    # synthesized matches exist - see below for why synthesized matches must
    # never suppress each other via this same logic.
    kept = [m for m in matches if not _is_outclassed(m, matches)]

    synthesized = _synthesize_column_labeled_rows(text)
    if synthesized is not None:
        # Offset past the real text's own length so these synthetic matches
        # can never spatially overlap with (and so never interact with the
        # containment-suppression of) anything found in the pass above.
        offset = len(text) + 2
        # A small table's header can sometimes already sit close enough to
        # its own value for a label-anchored detector to match it directly
        # on the real (unsynthesized) text too - the synthesized pass would
        # then just be re-finding the identical value a second time. Skip
        # adding a synthesized match whose (detector, text) is already
        # present from the real-text pass, rather than showing the same
        # finding twice.
        already_found = {(m.detector, m.text) for m in matches}
        synthesized_matches: List[Match] = []
        for module in _LABEL_ANCHORED_MODULES:
            synthesized_matches.extend(module.detect(synthesized))
        synthesized_matches.extend(mentions.detect_special_category_labels(synthesized))
        # Appended straight to `kept` with NO containment-suppression pass
        # among themselves - real reported bug: NAME_ADDRESS_COMBO's span is
        # deliberately record-wide by design (it spans from "Name:" through
        # the paired "Address:" value *inclusive of everything between*, see
        # identity_combo.py's module comment), so on a synthesized row that
        # also has a DOB/MRN/PASSWORD/BIOMETRIC_DATA field, its span
        # necessarily *contains* every other field's synthesized match at
        # equal-or-lower confidence, which _is_outclassed would then treat as
        # "already explained by the bigger match" and silently drop - even
        # though NAME_ADDRESS_COMBO and DOB are reporting two genuinely
        # different pieces of information about the same record, not two
        # competing interpretations of the same literal text (unlike, say,
        # CNIC's tail digits also matching NTN's pattern on the real-text
        # pass, which _is_outclassed above is correctly still applied to).
        for m in synthesized_matches:
            if (m.detector, m.text) in already_found:
                continue
            kept.append(_shift(m, offset))

    return sorted(kept, key=lambda m: m.start)
