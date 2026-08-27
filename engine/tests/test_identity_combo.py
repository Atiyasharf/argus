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


def test_combined_label_matches_directly_at_high_confidence():
    text = "Full Name + Address: Test User 1, House 1, Street 2, Sector G-2, Islamabad"
    matches = identity_combo.detect(text)
    assert len(matches) == 1
    assert matches[0].metadata["kind"] == "combined_label"
    assert matches[0].confidence == Confidence.HIGH
    assert "Islamabad" in matches[0].text


def test_combined_label_does_not_also_trigger_separate_pairing():
    # "Address:" is a literal substring of "Full Name + Address:" - without
    # excluding it, the separate-labels pairing logic could independently
    # (mis)match that embedded "Address:" against some unrelated "Name:"
    # label elsewhere in the same record, producing a bogus second match
    # spanning everything in between the two.
    text = (
        "Full Name: Test User 1  Date of Birth: 1971-02-02  "
        "Full Name + Address: Test User 1, House 1, Islamabad"
    )
    matches = identity_combo.detect(text)
    assert len(matches) == 1
    assert matches[0].metadata["kind"] == "combined_label"


def test_double_space_separated_value_is_not_truncated():
    # Regression: an intermediate version of the shared field-boundary regex
    # stopped the address capture one word early on double-space-separated
    # (synthesized tabular) text, dropping the last word of the value.
    text = "Full Name + Address: Test User 1, House 1, Street 2, Sector G-2, Islamabad  Biometric Data Type: x"
    matches = identity_combo.detect(text)
    assert len(matches) == 1
    assert matches[0].text.endswith("Islamabad")


def test_urdu_script_name_and_address_labels():
    text = "نام: احمد علی\nپتہ: گھر نمبر 1، لاہور"
    matches = identity_combo.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_roman_urdu_name_and_address_labels():
    text = "Naam: Ahmad Ali\nPata: Ghar number 1, Lahore"
    matches = identity_combo.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_urdu_combined_label_matches_directly():
    text = "نام اور پتہ: احمد علی، گھر نمبر 1، لاہور"
    matches = identity_combo.detect(text)
    assert len(matches) == 1
    assert matches[0].metadata["kind"] == "combined_label"
    assert matches[0].confidence == Confidence.HIGH
