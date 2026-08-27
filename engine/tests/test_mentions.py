from engine.detectors import mentions
from engine.detectors.base import Confidence


def test_patient_record_phrase_matches_low():
    matches = mentions.detect("The patient was diagnosed with hypertension per clinical notes.")
    detectors = {m.detector for m in matches}
    assert "PATIENT_RECORD" in detectors
    assert all(m.confidence == Confidence.LOW for m in matches if m.detector == "PATIENT_RECORD")


def test_insurance_details_phrase_matches():
    matches = mentions.detect("Policy Number: HC-88213, sum insured Rs 500,000.")
    detectors = {m.detector for m in matches}
    assert "INSURANCE_DETAILS" in detectors


def test_contract_phrase_matches():
    matches = mentions.detect("This Agreement is entered into between the parties, witnesseth as follows.")
    detectors = {m.detector for m in matches}
    assert "CONTRACT" in detectors


def test_trade_secret_phrase_matches():
    matches = mentions.detect("Marked proprietary and confidential - internal distribution only.")
    detectors = {m.detector for m in matches}
    assert "TRADE_SECRET" in detectors


def test_mna_document_phrase_matches():
    matches = mentions.detect("The due diligence phase preceded the definitive agreement.")
    detectors = {m.detector for m in matches}
    assert "MNA_DOCUMENT" in detectors


def test_cdr_phrase_matches():
    matches = mentions.detect("The call detail record shows a 12-minute call duration.")
    detectors = {m.detector for m in matches}
    assert "CDR" in detectors


def test_court_record_phrase_matches():
    matches = mentions.detect("Case Number 123/2024, the plaintiff and defendant appeared.")
    detectors = {m.detector for m in matches}
    assert "COURT_RECORD" in detectors


# ---------------------------------------------- Bucket C: labeled-field only


def test_religion_label_matches_medium():
    matches = mentions.detect("Religion: Muslim")
    assert len(matches) == 1
    assert matches[0].detector == "RELIGION"
    assert matches[0].text == "Muslim"
    assert matches[0].confidence == Confidence.MEDIUM


def test_ethnicity_label_matches():
    matches = mentions.detect("Ethnicity: Punjabi")
    assert len(matches) == 1
    assert matches[0].detector == "ETHNICITY"


def test_political_affiliation_label_matches():
    matches = mentions.detect("Political Affiliation: PTI")
    assert len(matches) == 1
    assert matches[0].detector == "POLITICAL_AFFILIATION"


def test_sexual_orientation_label_matches():
    matches = mentions.detect("Sexual Orientation: Bisexual")
    assert len(matches) == 1
    assert matches[0].detector == "SEXUAL_ORIENTATION"


def test_criminal_record_label_matches():
    matches = mentions.detect("Criminal Record: Convicted of fraud in 2019.")
    assert len(matches) == 1
    assert matches[0].detector == "CRIMINAL_RECORD"


def test_bare_group_name_mentions_do_not_match():
    # The whole point of requiring a label for Bucket C: ordinary, harmless
    # use of these words in prose must never be flagged.
    text = "I love Punjabi cuisine and visited a Muslim-majority country on holiday."
    matches = mentions.detect(text)
    special_category_detectors = {"RELIGION", "ETHNICITY", "POLITICAL_AFFILIATION", "SEXUAL_ORIENTATION", "CRIMINAL_RECORD"}
    assert not any(m.detector in special_category_detectors for m in matches)


def test_blank_labeled_value_does_not_match():
    assert mentions.detect("Sexual Orientation: Prefer not to say") == []
    assert mentions.detect("Religion: N/A") == []


def test_no_match_in_unrelated_text():
    assert mentions.detect("Nothing sensitive here.") == []


# --------------------------------------------------------------- Urdu/Roman Urdu


def test_urdu_script_content_category_phrase_matches():
    matches = mentions.detect("مریض کا ریکارڈ اپڈیٹ کیا گیا۔")
    detectors = {m.detector for m in matches}
    assert "PATIENT_RECORD" in detectors


def test_roman_urdu_content_category_phrase_matches():
    matches = mentions.detect("Mareez ka record update kiya gaya.")
    detectors = {m.detector for m in matches}
    assert "PATIENT_RECORD" in detectors


def test_urdu_script_religion_label_matches():
    matches = mentions.detect("مذہب: مسلمان")
    assert len(matches) == 1
    assert matches[0].detector == "RELIGION"


def test_roman_urdu_religion_label_matches():
    matches = mentions.detect("Mazhab: Musalman")
    assert len(matches) == 1
    assert matches[0].detector == "RELIGION"


def test_urdu_script_ethnicity_label_matches():
    matches = mentions.detect("ذات: پنجابی")
    assert len(matches) == 1
    assert matches[0].detector == "ETHNICITY"


def test_urdu_script_criminal_record_label_matches():
    matches = mentions.detect("مجرمانہ ریکارڈ: 2019 میں فراڈ کا مجرم۔")
    assert len(matches) == 1
    assert matches[0].detector == "CRIMINAL_RECORD"
