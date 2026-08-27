from engine.detectors import passport
from engine.detectors.base import Confidence


def test_valid_passport_no_context_is_medium():
    text = "Reference number PA1234567 was archived."
    matches = passport.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "PA1234567"
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["plausible"] is True


def test_valid_passport_with_context_is_high():
    text = "My passport number is PA1234567."
    matches = passport.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_lowercase_prefix_still_matches():
    text = "My passport number is pa1234567."
    matches = passport.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "pa1234567"
    assert matches[0].confidence == Confidence.HIGH


def test_degenerate_digits_is_low():
    text = "Placeholder value PA0000000 in the sample form."
    matches = passport.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["plausible"] is False


def test_wrong_prefix_does_not_match():
    text = "Not a passport: AB1234567 or DP1234567."
    assert passport.detect(text) == []


def test_wrong_digit_count_does_not_match():
    text = "Not a passport: PA123456 or PA12345678."
    assert passport.detect(text) == []


def test_travel_document_keyword_is_high():
    text = "Travel document PA1234567 expires next year."
    matches = passport.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_no_match_in_unrelated_text():
    assert passport.detect("Nothing sensitive here.") == []


def test_urdu_script_context_is_high():
    text = "پاسپورٹ نمبر PA1234567"
    matches = passport.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_roman_urdu_context_is_high():
    text = "Safri dastavez PA1234567 hai."
    matches = passport.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
