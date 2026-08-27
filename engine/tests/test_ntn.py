from engine.detectors import ntn
from engine.detectors.base import Confidence

# 1*2 + 2*3 + 3*4 + 4*5 + 5*6 + 6*7 + 7*8 = 168 -> check digit 8
VALID_NTN = "1234567-8"
BAD_CHECK_DIGIT_NTN = "1234567-0"


def test_bare_seven_digits_no_context_is_low():
    text = "Order reference 1234567 was closed."
    matches = ntn.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "1234567"
    assert matches[0].confidence == Confidence.LOW


def test_valid_check_digit_no_context_is_medium():
    text = f"Recorded value {VALID_NTN} in the ledger."
    matches = ntn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["checksum_valid"] is True


def test_context_keyword_forces_high_even_without_check_digit():
    text = "Our NTN is 1234567 for tax filing purposes."
    matches = ntn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_context_keyword_with_valid_check_digit_is_high():
    text = f"FBR record: NTN {VALID_NTN}."
    matches = ntn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_bad_check_digit_no_context_is_low():
    text = f"Sample value {BAD_CHECK_DIGIT_NTN} used in fixtures."
    matches = ntn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["checksum_valid"] is False


def test_no_match_in_unrelated_text():
    assert ntn.detect("Nothing sensitive here.") == []


def test_urdu_script_context_is_high():
    text = "قومی ٹیکس نمبر 1234567"
    matches = ntn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_roman_urdu_context_is_high():
    text = "Qaumi tax number 1234567 hai."
    matches = ntn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
