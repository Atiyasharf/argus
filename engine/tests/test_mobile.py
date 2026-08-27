from engine.detectors import mobile
from engine.detectors.base import Confidence


def test_valid_prefix_no_context_is_medium():
    text = "Logged number 0300-1234567 in the ticket."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "0300-1234567"
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["valid_operator_prefix"] is True


def test_international_format_valid_prefix():
    text = "Reachable at +923211234567 for verification."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM


def test_context_keyword_is_high():
    text = "Call me on 0300-1234567 anytime."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_invalid_operator_prefix_is_low():
    text = "Logged number 0399-1234567 in the ticket."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["valid_operator_prefix"] is False


def test_non_mobile_prefix_does_not_match():
    text = "Landline 021-1234567 or fax 0212-1234567."
    assert mobile.detect(text) == []


def test_space_separated_local_format():
    text = "Logged number 0300 1234567 in the ticket."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "0300 1234567"
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["valid_operator_prefix"] is True


def test_space_separated_international_format():
    text = "Reachable at +92 321 1234567 for verification."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "+92 321 1234567"
    assert matches[0].confidence == Confidence.MEDIUM


def test_space_after_country_code_only():
    text = "Call +92 3211234567 anytime."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH  # "Call" is a context keyword


def test_no_match_in_unrelated_text():
    assert mobile.detect("Nothing sensitive here.") == []


def test_0092_international_format_valid_prefix():
    text = "Reachable at 00923211234567 for verification."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "00923211234567"
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["valid_operator_prefix"] is True


def test_0092_with_space_after_country_code():
    text = "Call 0092 321 1234567 anytime."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "0092 321 1234567"
    assert matches[0].confidence == Confidence.HIGH  # "Call" is a context keyword


def test_newer_scom_prefix_is_valid():
    text = "Logged number 0355-1234567 in the ticket."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["valid_operator_prefix"] is True


def test_newer_0370_block_prefix_is_valid():
    text = "Logged number 0375-1234567 in the ticket."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["valid_operator_prefix"] is True


def test_unallocated_gap_prefix_still_low():
    # 0365 falls in a gap between the confirmed 350-359 and 370-379 blocks -
    # still matches (any 03XX shape does), just doesn't get the confidence bump.
    text = "Logged number 0365-1234567 in the ticket."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["valid_operator_prefix"] is False


def test_3_4_split_space_grouping():
    text = "Logged number 0300 123 4567 in the ticket."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "0300 123 4567"
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["valid_operator_prefix"] is True


def test_3_4_split_dash_grouping():
    text = "Logged number 0300-123-4567 in the ticket."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "0300-123-4567"
    assert matches[0].confidence == Confidence.MEDIUM


def test_3_4_split_with_international_prefix():
    text = "Reachable at +92 300 123 4567 for verification."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "+92 300 123 4567"
    assert matches[0].confidence == Confidence.MEDIUM


def test_urdu_script_context_is_high():
    text = "رابطہ نمبر 0300-1234567"
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_roman_urdu_context_is_high():
    text = "Rabta number 0300-1234567 hai."
    matches = mobile.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
