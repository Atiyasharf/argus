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
