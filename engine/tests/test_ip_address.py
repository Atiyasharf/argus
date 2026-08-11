from engine.detectors import ip_address
from engine.detectors.base import Confidence


def test_public_ip_with_context_is_high():
    matches = ip_address.detect("Client IP address 8.8.8.8 flagged for review.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
    assert matches[0].metadata["private_or_reserved"] is False


def test_public_ip_without_context_is_medium():
    matches = ip_address.detect("Connection came from 8.8.8.8 last night.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.MEDIUM


def test_private_ip_is_low():
    matches = ip_address.detect("Internal server at 192.168.1.10 responded.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["private_or_reserved"] is True


def test_loopback_is_low():
    matches = ip_address.detect("Bound to 127.0.0.1 for local testing.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW


def test_ipv6_full_form():
    matches = ip_address.detect("Address 2001:0db8:85a3:0000:0000:8a2e:0370:7334 was logged.")
    assert len(matches) == 1


def test_out_of_range_octet_does_not_match():
    assert ip_address.detect("Version 999.999.999.999 is not real.") == []


def test_no_match_in_unrelated_text():
    assert ip_address.detect("Nothing sensitive here.") == []
