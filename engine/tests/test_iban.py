from engine.detectors import iban_pk
from engine.detectors.base import Confidence

# PK45SCBL0000123456789012 has a verified-correct ISO 13616 mod-97 check digit (45).
VALID_IBAN = "PK45SCBL0000123456789012"
# Same BBAN, check digits zeroed out -> fails the mod-97 check.
BAD_CHECKSUM_IBAN = "PK00SCBL0000123456789012"


def test_checksum_valid_helper():
    assert iban_pk.mod97_checksum_valid(VALID_IBAN) is True
    assert iban_pk.mod97_checksum_valid(BAD_CHECKSUM_IBAN) is False


def test_valid_iban_no_context_is_medium():
    text = f"Reference: {VALID_IBAN} recorded in the ledger."
    matches = iban_pk.detect(text)
    assert len(matches) == 1
    assert matches[0].text == VALID_IBAN
    assert matches[0].confidence == Confidence.MEDIUM


def test_valid_iban_with_context_is_high():
    text = f"Please wire funds to IBAN {VALID_IBAN}."
    matches = iban_pk.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_bad_checksum_is_low():
    text = f"Sample format string {BAD_CHECKSUM_IBAN} used in docs."
    matches = iban_pk.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["checksum_valid"] is False


def test_wrong_length_does_not_match():
    text = "Not an IBAN: PK45SCBL00001234567890 or PK45SCBL000012345678901234"
    assert iban_pk.detect(text) == []


def test_no_match_in_unrelated_text():
    assert iban_pk.detect("Nothing sensitive here.") == []


def test_space_grouped_print_format_is_detected():
    # PK45 SCBL 0000 1234 5678 9012 - the standard ISO print grouping real
    # bank statements/documents use, not the compact form.
    spaced = "PK45 SCBL 0000 1234 5678 9012"
    text = f"Please wire funds to IBAN {spaced}."
    matches = iban_pk.detect(text)
    assert len(matches) == 1
    assert matches[0].text == spaced
    assert matches[0].confidence == Confidence.HIGH
    assert matches[0].metadata["checksum_valid"] is True


def test_space_grouped_format_without_context_is_medium():
    spaced = "PK45 SCBL 0000 1234 5678 9012"
    text = f"Reference: {spaced} recorded in the ledger."
    matches = iban_pk.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM


def test_urdu_script_context_is_high():
    text = f"اکاؤنٹ نمبر {VALID_IBAN}"
    matches = iban_pk.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_roman_urdu_context_is_high():
    text = f"Bank khata {VALID_IBAN} hai."
    matches = iban_pk.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
