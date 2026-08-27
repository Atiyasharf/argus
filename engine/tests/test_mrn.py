from engine.detectors import mrn
from engine.detectors.base import Confidence


def test_bare_label_no_context_is_medium():
    text = "MRN: 123456 was pulled from the archive."
    matches = mrn.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "123456"
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["plausible"] is True


def test_patient_id_label_self_satisfies_high_confidence():
    text = "Patient ID: 123456 was updated."
    matches = mrn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_medical_record_number_label_self_satisfies_high_confidence():
    text = "Medical Record Number: 123456 on file."
    matches = mrn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_terse_label_with_secondary_context_is_high():
    text = "Hospital admission notes reference MRN: 123456."
    matches = mrn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_hyphenated_hospital_style_id():
    text = "MR# PIMS-2024-00981 was flagged for review."
    matches = mrn.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "PIMS-2024-00981"
    assert matches[0].confidence == Confidence.MEDIUM


def test_too_few_digits_is_low():
    text = "MRN: AAA was a placeholder value."
    matches = mrn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["plausible"] is False


def test_degenerate_repeated_value_is_low():
    text = "MRN: 111111 used in the sample form."
    matches = mrn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["plausible"] is False


def test_bare_number_without_label_does_not_match():
    assert mrn.detect("Record 123456 archived.") == []


def test_no_match_in_unrelated_text():
    assert mrn.detect("Nothing sensitive here.") == []


def test_urdu_script_label_self_satisfies_high_confidence():
    text = "مریض نمبر: 123456 اپڈیٹ ہوا۔"
    matches = mrn.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "123456"
    assert matches[0].confidence == Confidence.HIGH


def test_roman_urdu_label_self_satisfies_high_confidence():
    text = "Mareez Number: 123456 update hua."
    matches = mrn.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
