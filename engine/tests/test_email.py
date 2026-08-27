from engine.detectors import email
from engine.detectors.base import Confidence


def test_basic_email_with_context_is_high():
    matches = email.detect("Contact email: ali.raza@example.pk for details.")
    assert len(matches) == 1
    assert matches[0].text == "ali.raza@example.pk"
    assert matches[0].confidence == Confidence.HIGH


def test_email_without_context_is_medium():
    matches = email.detect("Reach out to ali.raza@example.pk sometime.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM


def test_email_with_plus_and_subdomain():
    matches = email.detect("noreply+alerts@mail.example.co.uk sent this.")
    assert len(matches) == 1


def test_no_match_in_unrelated_text():
    assert email.detect("Nothing sensitive here.") == []


def test_urdu_script_context_is_high():
    matches = email.detect("ای میل: ali.raza@example.pk پر رابطہ کریں۔")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
