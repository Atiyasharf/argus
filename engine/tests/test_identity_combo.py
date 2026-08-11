from engine.detectors import identity_combo
from engine.detectors.base import Confidence


def test_name_and_address_on_separate_lines():
    text = "Name: Ali Raza\nAddress: House 12, Street 4, Lahore"
    matches = identity_combo.detect(text)
    assert len(matches) == 1
    assert "Ali Raza" in matches[0].text
    assert "Lahore" in matches[0].text
    assert matches[0].confidence == Confidence.HIGH


def test_full_name_label_variant():
    text = "Full Name: Ayesha Khan, Address: Flat 3B, Clifton, Karachi"
    matches = identity_combo.detect(text)
    assert len(matches) == 1


def test_does_not_swallow_unrelated_fields_on_same_line():
    text = "Name: Ali Raza, Address: House 1, Lahore, Card: 4111 1111 1111 1111, Email: ali@example.pk"
    matches = identity_combo.detect(text)
    assert len(matches) == 1
    assert "Card" not in matches[0].text
    assert "Email" not in matches[0].text


def test_name_only_no_address_does_not_match():
    assert identity_combo.detect("Just a Name: Bilal mentioned here with no address anywhere.") == []


def test_address_only_no_name_does_not_match():
    assert identity_combo.detect("Address: 123 Main Street, Karachi, nothing else here.") == []


def test_blank_name_value_is_medium():
    text = "Name: N/A\nAddress: Unknown"
    matches = identity_combo.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["name_looks_plausible"] is False


def test_far_apart_fields_are_not_paired():
    text = "Name: Ali Raza\n\n" + ("filler text. " * 100) + "\nAddress: somewhere far away"
    assert identity_combo.detect(text) == []


def test_no_match_in_unrelated_text():
    assert identity_combo.detect("Nothing sensitive here.") == []
