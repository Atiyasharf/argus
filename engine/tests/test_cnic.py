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


def test_no_match_in_unrelated_text():
    assert cnic.detect("Nothing sensitive here.") == []
