from engine.detectors import gps_coordinates
from engine.detectors.base import Confidence


def test_valid_pair_with_context_is_high():
    matches = gps_coordinates.detect("GPS location: 31.5204, 74.3587 recorded.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_valid_pair_without_context_is_medium():
    matches = gps_coordinates.detect("Somewhere near 31.5204, 74.3587 last seen.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM


def test_negative_longitude():
    matches = gps_coordinates.detect("Coordinates: 40.7128, -74.0060 for New York.")
    assert len(matches) == 1


def test_null_island_is_low():
    matches = gps_coordinates.detect("Default value 0.0000, 0.0000 in the template.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["degenerate"] is True


def test_out_of_range_does_not_match():
    assert gps_coordinates.detect("Value 200.1234, 500.5678 is nonsense.") == []


def test_no_match_in_unrelated_text():
    assert gps_coordinates.detect("Nothing sensitive here.") == []


def test_urdu_script_context_is_high():
    matches = gps_coordinates.detect("مقام: 31.5204, 74.3587 ریکارڈ ہوا۔")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_roman_urdu_context_is_high():
    matches = gps_coordinates.detect("Muqam: 31.5204, 74.3587 record hua.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
