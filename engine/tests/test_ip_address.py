from engine.detectors import ip_address
from engine.detectors.base import Confidence


def test_public_ip_with_context_is_high():
    matches = ip_address.detect("Client IP address 8.8.8.8 flagged for review.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH
    assert matches[0].metadata["private_or_reserved"] is False
    assert matches[0].metadata["near_document_reference_keyword"] is False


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


def test_clause_number_is_low():
    # Real false positive seen on ISO 27001 course-material docx headings -
    # a dotted 4-number clause reference matches the IPv4 shape exactly.
    matches = ip_address.detect("See Clause 7.2.1.4 for the control text.")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["near_document_reference_keyword"] is True


def test_issue_version_number_is_low():
    matches = ip_address.detect("Security of Human Resources - Issue 2.1.3.4")
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["near_document_reference_keyword"] is True


def test_public_ip_with_context_far_from_negative_keyword_still_high():
    # A negative keyword outside the 20-char window shouldn't suppress a
    # real, contextually-flagged IP elsewhere in the same text.
    text = "Chapter 1 introduction. " + "x" * 30 + " Client IP address 8.8.8.8 flagged."
    matches = ip_address.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.HIGH


def test_bare_numbered_heading_at_line_start_is_low():
    # Real false positive: a docx heading numbered "3.1.2.1 Some Title" with
    # no keyword like "clause"/"section" next to it at all - the only signal
    # is that it's alone at the start of a line, followed by title text.
    text = "Some intro paragraph.\n3.1.2.1 Access Control Reviews\nMore body text."
    matches = ip_address.detect(text)
    assert len(matches) == 1
    assert matches[0].text == "3.1.2.1"
    assert matches[0].confidence == Confidence.LOW
    assert matches[0].metadata["looks_like_heading_number"] is True


def test_numbered_heading_at_start_of_document_is_low():
    text = "3.1.2.1 Access Control Reviews\nBody text follows."
    matches = ip_address.detect(text)
    assert len(matches) == 1
    assert matches[0].confidence == Confidence.LOW


def test_dotted_number_mid_sentence_is_not_treated_as_heading():
    matches = ip_address.detect("The server responded from 8.8.8.8 during the test.")
    assert len(matches) == 1
    assert matches[0].metadata["looks_like_heading_number"] is False
