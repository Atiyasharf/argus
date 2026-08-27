from engine.detectors import biometric
from engine.detectors.base import Confidence


def test_fingerprint_with_nadra_context():
    matches = biometric.detect("Fingerprints were captured during NADRA SIM registration.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM


def test_plural_fingerprints_matches():
    matches = biometric.detect("Two fingerprints are required for PTA biometric verification.")
    assert len(matches) >= 1


def test_facial_verification_with_pta_context():
    matches = biometric.detect("PTA is rolling out facial verification via the Pak ID app.")
    assert len(matches) == 1


def test_biometric_keyword_without_context_does_not_match():
    assert biometric.detect("The movie featured a dramatic fingerprint scene at the museum.") == []


def test_no_match_in_unrelated_text():
    assert biometric.detect("Nothing sensitive here.") == []


def test_labeled_field_matches_without_nadra_context():
    # The label itself is strong signal, independent of the NADRA/SIM
    # keyword-mention path - a record/spreadsheet cell can state "Biometric
    # Data Type: ..." with no other context words nearby at all.
    matches = biometric.detect("Biometric Data Type: Fictional biometric template")
    assert len(matches) == 1
    assert matches[0].text == "Fictional biometric template"
    assert matches[0].confidence == Confidence.HIGH
    assert matches[0].metadata["kind"] == "labeled-field"


def test_labeled_field_value_not_truncated_before_next_field():
    text = "Biometric Data Type: Fictional biometric template  Biometric Test Value: BIOMETRIC-TEST-0001"
    matches = biometric.detect(text)
    label_matches = [m for m in matches if m.metadata.get("kind") == "labeled-field"]
    assert any(m.text == "Fictional biometric template" for m in label_matches)
    assert any(m.text == "BIOMETRIC-TEST-0001" for m in label_matches)


def test_urdu_script_keyword_with_nadra_context():
    matches = biometric.detect("نادرا رجسٹریشن کے دوران انگوٹھے کا نشان لیا گیا۔")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM


def test_urdu_script_labeled_field_is_high():
    matches = biometric.detect("بایومیٹرک ڈیٹا: نمونہ ٹیمپلیٹ")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
    assert matches[0].metadata["kind"] == "labeled-field"
