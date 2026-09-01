import ipaddress
import re
from typing import List

from .base import Confidence, Match, has_nearby_keyword

NAME = "IP_ADDRESS"

_OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
IPV4_PATTERN = re.compile(rf"\b{_OCTET}\.{_OCTET}\.{_OCTET}\.{_OCTET}\b")
# Full 8-group IPv6 only (no "::" zero-compression form) - that shorthand is
# common but its regex is notoriously error-prone; the uncompressed form
# already covers logs/config files, the most likely place a raw address
# shows up in scanned text.
IPV6_PATTERN = re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}\b")

CONTEXT_KEYWORDS = ["ip address", "ip:", "client ip", "source ip", "server", "host"]

# A dotted 4-number sequence is just as often a document reference as a real
# IP - clause/control numbering ("7.2.1.4"), version/issue lines ("Issue
# 2.1.3.4"), page/figure/table numbers. These words showing up right next to
# the match are a strong signal it's document structure, not a network
# address - seen for real on ISO 27001 course-material docx headings, where
# every such match was a false positive.
NEGATIVE_CONTEXT_KEYWORDS = [
    "issue", "version", "revision", "rev.", "clause", "section", "annex",
    "appendix", "chapter", "part", "control", "figure", "table", "page",
]


def _is_private_or_reserved(value: str) -> bool:
    """A private/loopback/link-local address (10.x, 192.168.x, 127.x, ...)
    identifies a position on someone's internal network, not a specific
    person the way a public IP tied to an ISP account can - real signal, but
    weaker."""
    try:
        addr = ipaddress.ip_address(value)
    except ValueError:
        return False
    return addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved


def detect(text: str) -> List[Match]:
    matches = []
    for pattern in (IPV4_PATTERN, IPV6_PATTERN):
        for m in pattern.finditer(text):
            raw = m.group()
            private = _is_private_or_reserved(raw)
            near_negative = has_nearby_keyword(text, m.start(), m.end(), NEGATIVE_CONTEXT_KEYWORDS, window=20)

            if near_negative:
                confidence = Confidence.LOW
            elif private:
                confidence = Confidence.LOW
            elif has_nearby_keyword(text, m.start(), m.end(), CONTEXT_KEYWORDS):
                confidence = Confidence.HIGH
            else:
                confidence = Confidence.MEDIUM

            matches.append(
                Match(
                    detector=NAME,
                    text=raw,
                    start=m.start(),
                    end=m.end(),
                    confidence=confidence,
                    metadata={"private_or_reserved": private, "near_document_reference_keyword": near_negative},
                )
            )
    return matches
