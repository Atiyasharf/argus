from engine.detectors import api_key
from engine.detectors.base import Confidence


def test_aws_access_key_is_high():
    matches = api_key.detect("AWS key AKIAABCDEFGHIJKLMNOP was leaked.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
    assert matches[0].metadata["kind"] == "known_prefix"


def test_github_token_is_high():
    matches = api_key.detect("token: ghp_1234567890abcdefghij1234567890abcdef")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_google_api_key_is_high():
    matches = api_key.detect("key=AIzaSyD1234567890abcdefghijklmnopqrstuv")
    assert len(matches) == 1


def test_labeled_generic_secret_is_medium():
    matches = api_key.detect("api_key: sk_test_abcdefghijklmnop1234")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM
    assert matches[0].metadata["kind"] == "labeled_generic"


def test_known_prefix_not_duplicated_by_labeled_pattern():
    matches = api_key.detect("api_key: AKIAABCDEFGHIJKLMNOP")
    assert len(matches) == 1
    assert matches[0].metadata["kind"] == "known_prefix"


def test_no_match_in_unrelated_text():
    assert api_key.detect("Nothing sensitive here.") == []
