from engine.detectors import _is_outclassed, detect_all
from engine.detectors.base import Confidence, Match


def test_ntn_tail_of_cnic_is_suppressed():
    text = "My CNIC is 42101-1234567-1."
    matches = detect_all(text)
    types = {m.detector for m in matches}
    assert "CNIC" in types
    assert "NTN" not in types


def test_ntn_tail_of_mobile_number_is_suppressed():
    text = "Call me on 0300-1234567 anytime."
    matches = detect_all(text)
    types = {m.detector for m in matches}
    assert "MOBILE_PK" in types
    assert "NTN" not in types


def test_standalone_ntn_shaped_number_is_not_suppressed():
    # Nothing else matches these digits, so the coincidental Low-confidence
    # NTN guess should survive - suppression only fires when a different
    # detector's match actually contains this one.
    text = "Order reference 1234567 was closed."
    matches = detect_all(text)
    ntn_matches = [m for m in matches if m.detector == "NTN"]
    assert len(ntn_matches) == 1
    assert ntn_matches[0].confidence == Confidence.LOW


def test_real_ntn_with_context_is_not_suppressed():
    # High-confidence NTN with no containing match from another detector.
    text = "Our NTN is 1234567-8 for tax filing."
    matches = detect_all(text)
    ntn_matches = [m for m in matches if m.detector == "NTN"]
    assert len(ntn_matches) == 1
    assert ntn_matches[0].confidence == Confidence.HIGH


def _match(detector: str, start: int, end: int, confidence: Confidence) -> Match:
    return Match(detector=detector, text="x" * (end - start), start=start, end=end, confidence=confidence)


def test_outclassed_requires_strictly_higher_confidence():
    # Same span, same confidence, different detectors: neither has more claim
    # than the other, so neither is suppressed - only a strictly more
    # confident containing match suppresses the one it contains.
    a = _match("A", 0, 10, Confidence.LOW)
    b = _match("B", 0, 10, Confidence.LOW)
    assert _is_outclassed(a, [a, b]) is False
    assert _is_outclassed(b, [a, b]) is False


def test_outclassed_by_strictly_higher_confidence_containing_match():
    inner = _match("A", 2, 8, Confidence.LOW)
    outer = _match("B", 0, 10, Confidence.HIGH)
    assert _is_outclassed(inner, [inner, outer]) is True
    assert _is_outclassed(outer, [inner, outer]) is False


def test_not_outclassed_when_spans_dont_contain_each_other():
    a = _match("A", 0, 5, Confidence.LOW)
    b = _match("B", 10, 15, Confidence.HIGH)
    assert _is_outclassed(a, [a, b]) is False
    assert _is_outclassed(b, [a, b]) is False


def test_not_outclassed_by_same_detector():
    # A detector's own two matches never suppress each other - suppression is
    # specifically about one detector explaining another's coincidental hit.
    a = _match("A", 0, 10, Confidence.LOW)
    b = _match("A", 2, 8, Confidence.HIGH)
    assert _is_outclassed(a, [a, b]) is False
    assert _is_outclassed(b, [a, b]) is False


def test_no_match_in_unrelated_text():
    assert detect_all("Nothing sensitive here.") == []
