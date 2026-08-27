from engine.detectors import cnic
from engine.detectors.base import Confidence


def test_valid_cnic_no_context_is_medium():
    text = "Reference number 42101-1234567-1 was archived."
    matches = cnic.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "42101-1234567-1"
    assert matches[0].confidence == Confidence.MEDIUM


def test_valid_cnic_with_context_is_high():
    text = "My CNIC is 42101-1234567-1."
    matches = cnic.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_all_same_digit_is_low():
    text = "Placeholder value 11111-1111111-1 in the sample form."
    matches = cnic.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["structurally_valid"] is False


def test_leading_zero_is_low():
    text = "Test id 00001-1234567-1 used in fixtures."
    matches = cnic.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW


def test_wrong_group_lengths_do_not_match():
    text = "Not a CNIC: 4210-1234567-1 or 42101-123456-1 or 42101-1234567-12"
    matches = cnic.detect(text)
    assert matches == []


def test_bare_13_digits_no_context_is_low_even_if_structurally_valid():
    # Same digits as the valid dashed CNIC above, just with no separators -
    # a bare 13-digit run is far less distinctively CNIC-shaped, so it's
    # capped at Low without context regardless of structural validity.
    text = "Invoice reference 4210112345671 was archived."
    matches = cnic.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "4210112345671"
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["structurally_valid"] is True
    assert matches[0].metadata["has_separators"] is False


def test_bare_13_digits_with_context_is_high():
    text = "My CNIC is 4210112345671."
    matches = cnic.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_wrong_length_undashed_run_does_not_match():
    text = "Not a CNIC: 421011234567 or 42101123456712"
    assert cnic.detect(text) == []


def test_no_match_in_unrelated_text():
    assert cnic.detect("Nothing sensitive here.") == []


def test_urdu_script_context_is_high():
    text = "شناختی کارڈ 42101-1234567-1"
    matches = cnic.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_roman_urdu_context_is_high():
    text = "Shanakhti card number 42101-1234567-1 hai."
    matches = cnic.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
