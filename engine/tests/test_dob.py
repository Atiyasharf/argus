from engine.detectors import dob
from engine.detectors.base import Confidence


def test_numeric_dmy_with_label_is_high():
    matches = dob.detect("DOB: 15-08-1990")
    assert len(matches) == 1
    assert matches[0].text == "15-08-1990"
    assert matches[0].confidence == Confidence.HIGH


def test_iso_ymd_with_full_label_is_high():
    matches = dob.detect("Date of Birth: 1990-08-15")
    assert len(matches) == 1
    assert matches[0].text == "1990-08-15"
    assert matches[0].confidence == Confidence.HIGH


def test_day_month_name_year():
    matches = dob.detect("Born on 15 August 1990")
    assert len(matches) == 1
    assert matches[0].text == "15 August 1990"


def test_month_name_day_year():
    matches = dob.detect("D.O.B: August 15, 1990")
    assert len(matches) == 1
    assert matches[0].text == "August 15, 1990"


def test_slash_and_dot_separators():
    assert dob.detect("DOB: 15/08/1990")[0].text == "15/08/1990"
    assert dob.detect("DOB: 15.08.1990")[0].text == "15.08.1990"


def test_urdu_label():
    matches = dob.detect("تاریخ پیدائش: 15-08-1990")
    assert len(matches) == 1


def test_roman_urdu_label():
    matches = dob.detect("Tareekh e Paidaish: 15-08-1990")
    assert len(matches) == 1


def test_date_without_label_does_not_match():
    assert dob.detect("Meeting scheduled for 15-08-2025.") == []


def test_calendar_invalid_date_is_low():
    matches = dob.detect("DOB: 32-13-1990")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["valid_calendar_date"] is False


def test_implausible_year_is_medium():
    matches = dob.detect("DOB: 15-08-1850")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["valid_calendar_date"] is True
    assert matches[0].metadata["plausible_birth_year"] is False


def test_no_match_in_unrelated_text():
    assert dob.detect("Nothing sensitive here.") == []
