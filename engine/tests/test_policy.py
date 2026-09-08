import pytest

from engine.detectors.base import Confidence, Match
from engine.policy import Tier, classify_matches, get_pack_info, list_builtin_packs, load_policy_pack, overall_tier


def _match(detector: str) -> Match:
    return Match(detector=detector, text="x", start=0, end=1, confidence=Confidence.HIGH)


def test_default_pack_loads_expected_tiers():
    pack = load_policy_pack("default")
    assert pack["CNIC"] == Tier.RESTRICTED
    assert pack["IBAN_PK"] == Tier.RESTRICTED
    assert pack["NTN"] == Tier.CONFIDENTIAL
    assert pack["MOBILE_PK"] == Tier.INTERNAL
    assert pack["MRN"] == Tier.RESTRICTED
    assert pack["PASSPORT"] == Tier.RESTRICTED


def test_classify_matches_maps_each_detector():
    matches = [_match("CNIC"), _match("MOBILE_PK")]
    tiers = classify_matches(matches)
    assert tiers == [Tier.RESTRICTED, Tier.INTERNAL]


def test_unmapped_detector_defaults_to_restricted():
    tiers = classify_matches([_match("SOME_FUTURE_DETECTOR")])
    assert tiers == [Tier.RESTRICTED]


def test_confidence_does_not_affect_tier():
    low = Match(detector="MOBILE_PK", text="x", start=0, end=1, confidence=Confidence.LOW)
    high = Match(detector="MOBILE_PK", text="x", start=0, end=1, confidence=Confidence.HIGH)
    assert classify_matches([low]) == classify_matches([high])


def test_overall_tier_picks_highest():
    tiers = [Tier.INTERNAL, Tier.RESTRICTED, Tier.PUBLIC]
    assert overall_tier(tiers) == Tier.RESTRICTED


def test_overall_tier_of_empty_list_is_public():
    assert overall_tier([]) == Tier.PUBLIC


def test_unknown_policy_pack_raises():
    with pytest.raises(ValueError, match="Unknown policy pack"):
        load_policy_pack("does-not-exist")


_ALL_DETECTOR_NAMES = {
    "CNIC", "IBAN_PK", "NTN", "MOBILE_PK", "MRN", "PASSPORT",
    "DOB", "NAME_ADDRESS_COMBO", "BIOMETRIC_DATA",
    "CREDIT_CARD", "EMAIL", "IP_ADDRESS", "GPS_COORDINATES", "API_KEY", "PASSWORD", "VEHICLE_REGISTRATION",
    "TRANSACTION_RECORD", "PATIENT_RECORD", "PRESCRIPTION_LAB_RESULT", "INSURANCE_DETAILS", "CDR",
    "CHAT_CONTENT", "COURT_RECORD", "EMPLOYEE_RECORD", "PERFORMANCE_REVIEW", "CONTRACT", "TRADE_SECRET",
    "MNA_DOCUMENT",
    "RELIGION", "POLITICAL_AFFILIATION", "ETHNICITY", "SEXUAL_ORIENTATION", "CRIMINAL_RECORD",
}


def test_default_pack_covers_every_detector():
    pack = load_policy_pack("default")
    assert set(pack) == _ALL_DETECTOR_NAMES


@pytest.mark.parametrize("pack_name", ["banking", "telecom", "government", "healthcare"])
def test_industry_packs_load_and_cover_every_detector(pack_name):
    pack = load_policy_pack(pack_name)
    assert set(pack) == _ALL_DETECTOR_NAMES


@pytest.mark.parametrize("pack_name", ["eu-gdpr", "uae-pdpl"])
def test_international_packs_load_and_cover_every_detector(pack_name):
    pack = load_policy_pack(pack_name)
    assert set(pack) == _ALL_DETECTOR_NAMES


@pytest.mark.parametrize("pack_name", ["eu-gdpr", "uae-pdpl"])
def test_international_packs_lower_pakistan_statute_grounded_ids(pack_name):
    # CNIC/NTN/PASSPORT are `restricted`/`confidential` in default.yaml because
    # of Pakistan-specific confidentiality statutes (NADRA Ordinance, Income
    # Tax Ordinance §216) - neither GDPR nor the UAE PDPL names a bare
    # government-ID or tax-ID number as special-category/sensitive data, so
    # both international packs lower these relative to default.
    pack = load_policy_pack(pack_name)
    default = load_policy_pack("default")
    assert pack["CNIC"] == Tier.CONFIDENTIAL
    assert pack["NTN"] == Tier.INTERNAL
    assert pack["PASSPORT"] == Tier.CONFIDENTIAL
    assert default["CNIC"] == Tier.RESTRICTED
    assert default["NTN"] == Tier.CONFIDENTIAL
    assert default["PASSPORT"] == Tier.RESTRICTED


@pytest.mark.parametrize("pack_name", ["eu-gdpr", "uae-pdpl"])
def test_international_packs_keep_special_category_data_restricted(pack_name):
    # Both GDPR Art. 9 and the UAE PDPL's sensitive-personal-data definition
    # name these categories explicitly - unchanged from default.yaml.
    pack = load_policy_pack(pack_name)
    for detector in (
        "BIOMETRIC_DATA",
        "RELIGION",
        "POLITICAL_AFFILIATION",
        "ETHNICITY",
        "SEXUAL_ORIENTATION",
        "CRIMINAL_RECORD",
        "MRN",
        "PATIENT_RECORD",
        "PRESCRIPTION_LAB_RESULT",
    ):
        assert pack[detector] == Tier.RESTRICTED


def test_classify_matches_respects_an_international_policy():
    cnic_match = _match("CNIC")
    assert classify_matches([cnic_match], policy="default") == [Tier.RESTRICTED]
    assert classify_matches([cnic_match], policy="eu-gdpr") == [Tier.CONFIDENTIAL]


def test_banking_pack_elevates_ntn_and_mobile_above_default():
    banking = load_policy_pack("banking")
    default = load_policy_pack("default")
    assert banking["NTN"] == Tier.RESTRICTED
    assert default["NTN"] == Tier.CONFIDENTIAL
    assert banking["MOBILE_PK"] == Tier.CONFIDENTIAL
    assert default["MOBILE_PK"] == Tier.INTERNAL


def test_telecom_pack_elevates_mobile_to_restricted():
    telecom = load_policy_pack("telecom")
    assert telecom["MOBILE_PK"] == Tier.RESTRICTED
    assert telecom["NTN"] == Tier.INTERNAL


def test_government_pack_elevates_ntn_to_restricted():
    government = load_policy_pack("government")
    assert government["NTN"] == Tier.RESTRICTED


def test_healthcare_pack_matches_default_on_mrn_and_related_types():
    # MRN/PATIENT_RECORD/PRESCRIPTION_LAB_RESULT used to be a healthcare-only
    # elevation over default's `confidential`. The 2026-08-20 international-
    # standards review (policies/STANDARDS.md) moved default itself to
    # `restricted` - GDPR Art. 9 treats health data as special-category
    # unconditionally, not only inside a healthcare-specific pack - so
    # healthcare.yaml no longer diverges from default.yaml on these keys, or
    # on any other tier: every value in this pack now equals default's.
    healthcare = load_policy_pack("healthcare")
    default = load_policy_pack("default")
    assert healthcare == default
    assert healthcare["MRN"] == Tier.RESTRICTED
    assert healthcare["PATIENT_RECORD"] == Tier.RESTRICTED
    assert healthcare["PRESCRIPTION_LAB_RESULT"] == Tier.RESTRICTED
    assert healthcare["PRESCRIPTION_LAB_RESULT"] == Tier.RESTRICTED


def test_classify_matches_respects_selected_policy():
    mobile_match = _match("MOBILE_PK")
    assert classify_matches([mobile_match], policy="default") == [Tier.INTERNAL]
    assert classify_matches([mobile_match], policy="telecom") == [Tier.RESTRICTED]


def test_custom_tier_overrides_a_detector_not_in_any_pack():
    # A custom pattern's name is never in policies/*.yaml (it's per-
    # installation, stored in the database) - without custom_tiers it would
    # fail closed to Restricted; with it, the user's chosen tier applies,
    # independent of which policy pack is selected.
    match = _match("EMPLOYEE_ID")
    assert classify_matches([match], policy="default") == [Tier.RESTRICTED]
    assert classify_matches([match], policy="default", custom_tiers={"EMPLOYEE_ID": Tier.CONFIDENTIAL}) == [
        Tier.CONFIDENTIAL
    ]


def test_custom_tier_does_not_affect_builtin_detectors():
    cnic_match = _match("CNIC")
    assert classify_matches([cnic_match], policy="default", custom_tiers={"EMPLOYEE_ID": Tier.PUBLIC}) == [
        Tier.RESTRICTED
    ]


def test_get_pack_info_returns_name_description_and_tiers():
    info = get_pack_info("default")
    assert info["name"] == "default"
    assert len(info["description"]) > 0
    assert info["tiers"]["CNIC"] == Tier.RESTRICTED
    assert set(info["tiers"]) == _ALL_DETECTOR_NAMES


def test_list_builtin_packs_discovers_every_shipped_pack():
    # Discovered by scanning policies/*.yaml, not a hardcoded name list - see
    # engine/policy/engine.py's list_builtin_packs docstring.
    packs = list_builtin_packs()
    names = {p["name"] for p in packs}
    assert {"default", "banking", "telecom", "government", "healthcare", "eu-gdpr", "uae-pdpl"} <= names
    for pack in packs:
        assert len(pack["description"]) > 0
        assert set(pack["tiers"]) == _ALL_DETECTOR_NAMES
