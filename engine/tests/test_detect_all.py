from engine.detectors import _is_outclassed, detect_all
from engine.detectors.base import Confidence, Match
from engine.detectors.custom import CustomPatternDef


def test_ntn_tail_of_cnic_is_suppressed():
    text = "My CNIC is 42101-1234567-1."
    matches = detect_all(text)
    types = {m.detector for m in matches}
    assert "CNIC" in types
    assert "NTN" not in types


def test_ntn_tail_of_mobile_number_is_suppressed():
    text = "Call me on 0300-1234567 anytime."
    matches = detect_all(text)
    types = {m.detector for m in matches}
    assert "MOBILE_PK" in types
    assert "NTN" not in types


def test_standalone_ntn_shaped_number_is_not_suppressed():
    # Nothing else matches these digits, so the coincidental Low-confidence
    # NTN guess should survive - suppression only fires when a different
    # detector's match actually contains this one.
    text = "Order reference 1234567 was closed."
    matches = detect_all(text)
    ntn_matches = [m for m in matches if m.detector == "NTN"]
    assert len(ntn_matches) == 1
    assert ntn_matches[0].confidence == Confidence.LOW


def test_real_ntn_with_context_is_not_suppressed():
    # High-confidence NTN with no containing match from another detector.
    text = "Our NTN is 1234567-8 for tax filing."
    matches = detect_all(text)
    ntn_matches = [m for m in matches if m.detector == "NTN"]
    assert len(ntn_matches) == 1
    assert ntn_matches[0].confidence == Confidence.HIGH


def test_ntn_tail_of_cnic_is_suppressed_even_when_a_nearby_label_pushes_it_to_high():
    # Reported bug: a label meant for a *different*, later field ("NTN:") falls
    # within the CNIC-tail's own 40-char keyword window and pushes its
    # incidental NTN-shaped match to High too - tying the CNIC's own High
    # confidence. This must still suppress, even though it's no longer a
    # strictly-lower-confidence match.
    text = "CNIC: 30001-1000001-2 NTN: 1000001-1."
    matches = detect_all(text)
    cnic_matches = [m for m in matches if m.detector == "CNIC"]
    ntn_matches = [m for m in matches if m.detector == "NTN"]
    assert len(cnic_matches) == 1
    # Only the second, genuinely separate NTN field survives - not the
    # CNIC-tail's incidental match.
    assert len(ntn_matches) == 1
    assert ntn_matches[0].text == "1000001-1"


def _match(detector: str, start: int, end: int, confidence: Confidence) -> Match:
    return Match(detector=detector, text="x" * (end - start), start=start, end=end, confidence=confidence)


def test_identical_span_equal_confidence_keeps_both():
    # Two detectors independently agreeing on the *exact same* span at equal
    # confidence is treated as two real findings, not a tie to coin-flip away -
    # unlike a strictly-larger containing span at equal confidence (see below).
    a = _match("A", 0, 10, Confidence.LOW)
    b = _match("B", 0, 10, Confidence.LOW)
    assert _is_outclassed(a, [a, b]) is False
    assert _is_outclassed(b, [a, b]) is False


def test_identical_span_strictly_higher_confidence_suppresses():
    a = _match("A", 0, 10, Confidence.LOW)
    b = _match("B", 0, 10, Confidence.HIGH)
    assert _is_outclassed(a, [a, b]) is True
    assert _is_outclassed(b, [a, b]) is False


def test_outclassed_by_strictly_higher_confidence_containing_match():
    inner = _match("A", 2, 8, Confidence.LOW)
    outer = _match("B", 0, 10, Confidence.HIGH)
    assert _is_outclassed(inner, [inner, outer]) is True
    assert _is_outclassed(outer, [inner, outer]) is False


def test_outclassed_by_equally_confident_strictly_larger_containing_match():
    # The fix: a strictly *larger* containing span only needs to be at least
    # as confident, not strictly more, to suppress what it contains.
    inner = _match("A", 2, 8, Confidence.HIGH)
    outer = _match("B", 0, 10, Confidence.HIGH)
    assert _is_outclassed(inner, [inner, outer]) is True
    assert _is_outclassed(outer, [inner, outer]) is False


def test_not_outclassed_when_containing_span_is_less_confident():
    inner = _match("A", 2, 8, Confidence.HIGH)
    outer = _match("B", 0, 10, Confidence.LOW)
    assert _is_outclassed(inner, [inner, outer]) is False


def test_not_outclassed_when_spans_dont_contain_each_other():
    a = _match("A", 0, 5, Confidence.LOW)
    b = _match("B", 10, 15, Confidence.HIGH)
    assert _is_outclassed(a, [a, b]) is False
    assert _is_outclassed(b, [a, b]) is False


def test_not_outclassed_by_same_detector():
    # A detector's own two matches never suppress each other - suppression is
    # specifically about one detector explaining another's coincidental hit.
    a = _match("A", 0, 10, Confidence.LOW)
    b = _match("A", 2, 8, Confidence.HIGH)
    assert _is_outclassed(a, [a, b]) is False
    assert _is_outclassed(b, [a, b]) is False


def test_no_match_in_unrelated_text():
    assert detect_all("Nothing sensitive here.") == []


# --------------------------------------------------------- Custom patterns


def test_detect_all_applies_custom_patterns():
    definition = CustomPatternDef(name="EMPLOYEE_ID", pattern=r"EMP-\d{6}", confidence=Confidence.MEDIUM)
    text = "CNIC: 42101-1234567-1, Employee ID: EMP-123456"
    matches = detect_all(text, custom_patterns=[definition])
    detectors = {m.detector for m in matches}
    assert "CNIC" in detectors
    assert "EMPLOYEE_ID" in detectors


def test_detect_all_without_custom_patterns_arg_is_unaffected():
    # Backward compatibility: every existing caller that doesn't pass
    # custom_patterns (the default, None) must behave exactly as before.
    text = "CNIC: 42101-1234567-1"
    assert detect_all(text) == detect_all(text, custom_patterns=None)


def test_detect_all_custom_pattern_can_be_suppressed_by_a_more_confident_builtin():
    # A custom pattern that happens to coincidentally match a substring a
    # built-in detector already explains more confidently gets the same
    # containment-suppression treatment as any two built-in detectors would -
    # no special-casing for custom patterns in _is_outclassed.
    definition = CustomPatternDef(name="LOOSE_DIGITS", pattern=r"\d{7}", confidence=Confidence.LOW)
    text = "CNIC: 42101-1234567-1"
    matches = detect_all(text, custom_patterns=[definition])
    assert not any(m.detector == "LOOSE_DIGITS" for m in matches)


# ------------------------------------------ Tabular column-header synthesis
#
# Real reported bug: a wide tab-separated table ("Record ID  Full Name  Date
# of Birth  CNIC  ...") has its column headers on row 1 and each row's actual
# values far away from them, textually - too far for DOB/NAME_ADDRESS_COMBO/
# BIOMETRIC_DATA's label-adjacency requirement to ever see the label next to
# the value. detect_all() resynthesizes each row as "Header: value  Header2:
# value2  ..." and re-runs only the label-anchored detectors against that, so
# these still match tabular input without requiring every detector to know
# about table structure.


def _tab_table(*rows: str) -> str:
    return "\n".join(rows)


def test_dob_matches_via_column_header_synthesis():
    text = _tab_table(
        "Record ID\tFull Name\tDate of Birth\tCNIC",
        "1\tTest User 1\t1971-02-02\t30001-1000001-2",
    )
    matches = detect_all(text)
    dob_matches = [m for m in matches if m.detector == "DOB"]
    assert len(dob_matches) == 1
    assert dob_matches[0].text == "1971-02-02"
    # The format-based detector on the same row is completely unaffected.
    assert any(m.detector == "CNIC" for m in matches)


def test_name_address_combo_matches_via_combined_column_header():
    text = _tab_table(
        "Record ID\tFull Name + Address\tCNIC",
        "1\tTest User 1, House 1, Street 2, Islamabad\t30001-1000001-2",
    )
    matches = detect_all(text)
    combo_matches = [m for m in matches if m.detector == "NAME_ADDRESS_COMBO"]
    assert len(combo_matches) == 1
    assert "Islamabad" in combo_matches[0].text


def test_biometric_data_matches_via_labeled_column_even_without_nadra_context():
    text = _tab_table(
        "Record ID\tBiometric Data Type",
        "1\tFictional biometric template",
    )
    matches = detect_all(text)
    biometric_matches = [m for m in matches if m.detector == "BIOMETRIC_DATA"]
    assert any(m.text == "Fictional biometric template" for m in biometric_matches)


def test_format_based_detectors_are_not_duplicated_by_synthesis():
    # CNIC etc. already match on the real text with no label needed - the
    # synthesized pass only covers label-anchored detectors, so re-running
    # detect_all on tabular input must not produce a second CNIC match.
    text = _tab_table(
        "Record ID\tCNIC",
        "1\t30001-1000001-2",
    )
    matches = detect_all(text)
    cnic_matches = [m for m in matches if m.detector == "CNIC"]
    assert len(cnic_matches) == 1


def test_non_tabular_text_is_unaffected_by_synthesis():
    text = "Just a normal paragraph of text, not a table at all."
    assert detect_all(text) == []


def test_inconsistent_row_lengths_do_not_synthesize():
    # A header row followed by a data row with a different cell count isn't
    # a real table by this heuristic - bail out rather than guess wrong.
    text = "Header1\tHeader2\tHeader3\nonly\ttwo"
    matches = detect_all(text)
    assert matches == []


def test_dob_survives_alongside_name_address_combo_on_the_same_row():
    # Real reported bug: NAME_ADDRESS_COMBO's synthesized match deliberately
    # spans from "Name:" through the paired "Address:" value *inclusive of
    # everything between* (see identity_combo.py's module comment) - on a row
    # that also has a DOB column, that span then fully *contains* DOB's own
    # synthesized match at equal (High) confidence, which the old
    # containment-suppression logic treated as "already explained by the
    # bigger match" and silently dropped DOB entirely, even though the two
    # detectors report genuinely different information about the same
    # record, not a competing interpretation of the same literal text.
    text = _tab_table(
        "Full Name\tMobile\tCNIC\tDate of Birth\tAddress",
        "Test User 1\t0300-1234567\t30001-1000001-2\t1971-02-02\tHouse 1, Islamabad",
    )
    matches = detect_all(text)
    detectors = {m.detector for m in matches}
    assert "NAME_ADDRESS_COMBO" in detectors
    assert "DOB" in detectors
    dob_matches = [m for m in matches if m.detector == "DOB"]
    assert dob_matches[0].text == "1971-02-02"
