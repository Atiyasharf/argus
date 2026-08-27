from engine.detectors import vehicle_registration
from engine.detectors.base import Confidence


def test_dashed_plate_with_context():
    matches = vehicle_registration.detect("Vehicle registration LEA-1234 was reported stolen.")
    assert len(matches) == 1
    assert matches[0].text == "LEA-1234"
    assert matches[0].confidence == Confidence.MEDIUM


def test_space_separated_plate_with_context():
    matches = vehicle_registration.detect("Number plate KHI 786 seen at the checkpoint.")
    assert len(matches) == 1


def test_without_context_does_not_match():
    assert vehicle_registration.detect("The value LEA-1234 appeared with no other context.") == []


def test_common_city_abbreviation_with_i_matches():
    # "KHI" (Karachi) is a real, common informal city-code abbreviation that
    # contains "I" - the embossed plate's own random serial conventionally
    # avoids I/O/U, but that's a manufacturing detail, not a text-matching
    # rule, so this pattern doesn't exclude those letters (see the module
    # comment).
    matches = vehicle_registration.detect("Number plate KHI-1234 seen at the checkpoint.")
    assert len(matches) == 1


def test_no_match_in_unrelated_text():
    assert vehicle_registration.detect("Nothing sensitive here.") == []


def test_urdu_script_context_matches():
    matches = vehicle_registration.detect("گاڑی نمبر پلیٹ LEA-1234 چوری ہوئی۔")
    assert len(matches) == 1


def test_roman_urdu_context_matches():
    matches = vehicle_registration.detect("Gari number LEA-1234 checkpoint par dekhi gayi.")
    assert len(matches) == 1
