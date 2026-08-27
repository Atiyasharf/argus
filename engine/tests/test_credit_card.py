from engine.detectors import credit_card
from engine.detectors.base import Confidence


def test_valid_visa_with_context_is_high():
    matches = credit_card.detect("Card number: 4111 1111 1111 1111 was charged.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
    assert matches[0].metadata["luhn_valid"] is True


def test_valid_luhn_without_context_is_medium():
    matches = credit_card.detect("Reference value 4111111111111111 appeared in the log.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM


def test_invalid_luhn_is_low():
    matches = credit_card.detect("Random 16 digit number 1234567812345678 appears here.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["luhn_valid"] is False


def test_amex_15_digit_dashed():
    matches = credit_card.detect("Amex: 3782-822463-10005 on file.")
    assert len(matches) == 1


def test_too_short_does_not_match():
    assert credit_card.detect("Order number 123456789012 was placed.") == []


def test_no_match_in_unrelated_text():
    assert credit_card.detect("Nothing sensitive here.") == []


def test_does_not_bridge_across_unrelated_table_columns():
    # Real reported bug: the first version of this pattern allowed an
    # optional space/dash between *every* digit, meant to cover grouped card
    # numbers ("4111 1111 1111 1111") but actually matching far more than
    # that - in a tab-separated table row, it bridged straight across
    # unrelated columns (a Record ID + a DOB + the start of a CNIC) whenever
    # the combined digit/dash/space count landed in the 13-19 range.
    text = "1\t1971-02-02\t30001-1000001-2\t1000001-1\tPA0000001"
    assert credit_card.detect(text) == []


def test_does_not_bridge_across_cnic_tail_and_ntn():
    text = "30001-1000001-2\t1000001-1"
    assert credit_card.detect(text) == []


def test_urdu_script_context_is_high():
    matches = credit_card.detect("کریڈٹ کارڈ نمبر: 4111 1111 1111 1111 چارج ہوا۔")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
