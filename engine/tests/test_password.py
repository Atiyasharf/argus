from engine.detectors import password
from engine.detectors.base import Confidence


def test_real_looking_password_is_medium():
    matches = password.detect("Password: Summer2024! was reused.")
    assert len(matches) == 1
    assert matches[0].text == "Summer2024!"
    assert matches[0].confidence == Confidence.MEDIUM


def test_placeholder_value_is_low():
    matches = password.detect("Password: N/A")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW


def test_degenerate_repeated_value_is_low():
    matches = password.detect("Pwd: xxxxxxxx")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW


def test_pin_label():
    matches = password.detect("PIN: 4821")
    assert len(matches) == 1


def test_no_label_does_not_match():
    assert password.detect("The value Summer2024! appeared with no label.") == []


def test_no_match_in_unrelated_text():
    assert password.detect("Nothing sensitive here.") == []


def test_urdu_script_label():
    matches = password.detect("پاس ورڈ: Summer2024!")
    assert len(matches) == 1
    assert matches[0].text == "Summer2024!"
    assert matches[0].confidence == Confidence.MEDIUM
