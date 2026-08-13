import pytest

from engine.detectors.base import Confidence
from engine.detectors.custom import CustomPatternDef, InvalidPattern, detect_custom, validate_pattern


def test_validate_pattern_accepts_a_normal_regex():
    validate_pattern(r"EMP-\d{6}")  # should not raise


def test_validate_pattern_rejects_empty():
    with pytest.raises(InvalidPattern, match="empty"):
        validate_pattern("")


def test_validate_pattern_rejects_too_long():
    with pytest.raises(InvalidPattern, match="too long"):
        validate_pattern("a" * 500)


def test_validate_pattern_rejects_invalid_syntax():
    with pytest.raises(InvalidPattern, match="Not a valid pattern"):
        validate_pattern("[unclosed")


def test_validate_pattern_rejects_lookahead():
    # RE2 doesn't support lookahead/lookbehind at all - see the module
    # comment in engine/detectors/custom.py for why this is a deliberate
    # safety restriction, not a missing feature.
    with pytest.raises(InvalidPattern, match="lookahead"):
        validate_pattern(r"(?=foo)bar")


def test_validate_pattern_rejects_backreferences():
    with pytest.raises(InvalidPattern, match="backreferences"):
        validate_pattern(r"(\w+)\1")


def test_validate_pattern_error_message_has_no_raw_bytes():
    # Regression: re2's own exception carries its message as bytes, not str -
    # an earlier version let that leak into the user-facing message as
    # "b'...'" instead of a clean string.
    with pytest.raises(InvalidPattern) as exc_info:
        validate_pattern("[unclosed")
    assert "b'" not in str(exc_info.value)


def test_detect_custom_finds_matches():
    definition = CustomPatternDef(name="EMPLOYEE_ID", pattern=r"EMP-\d{6}", confidence=Confidence.MEDIUM)
    matches = detect_custom("Employee EMP-123456 and EMP-654321 both work here.", [definition])
    assert len(matches) == 2
    assert {m.text for m in matches} == {"EMP-123456", "EMP-654321"}
    assert all(m.detector == "EMPLOYEE_ID" for m in matches)
    assert all(m.confidence == Confidence.MEDIUM for m in matches)


def test_detect_custom_with_multiple_patterns():
    defs = [
        CustomPatternDef(name="EMPLOYEE_ID", pattern=r"EMP-\d{6}", confidence=Confidence.MEDIUM),
        CustomPatternDef(name="ASSET_TAG", pattern=r"AST-[A-Z]{2}\d{4}", confidence=Confidence.HIGH),
    ]
    text = "EMP-123456 owns asset AST-LT0042."
    matches = detect_custom(text, defs)
    detectors = {m.detector for m in matches}
    assert detectors == {"EMPLOYEE_ID", "ASSET_TAG"}


def test_detect_custom_with_no_patterns_returns_empty():
    assert detect_custom("EMP-123456", []) == []


def test_detect_custom_no_match_returns_empty():
    definition = CustomPatternDef(name="EMPLOYEE_ID", pattern=r"EMP-\d{6}", confidence=Confidence.MEDIUM)
    assert detect_custom("Nothing matches here.", [definition]) == []


def test_detect_custom_catastrophic_pattern_does_not_hang():
    # The whole point of using RE2 instead of stdlib re: this pattern is a
    # textbook ReDoS trigger under a backtracking engine (exponential time
    # against a long run of "a"s with no trailing match) - RE2 guarantees
    # linear time, so this test would hang forever under a naive
    # implementation instead of failing fast.
    definition = CustomPatternDef(name="EVIL", pattern=r"(a+)+$", confidence=Confidence.MEDIUM)
    text = "a" * 40 + "!"
    matches = detect_custom(text, [definition])  # must return promptly, not hang
    assert matches == []
