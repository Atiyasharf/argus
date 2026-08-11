import re
from typing import List

from .base import Confidence, Match

NAME = "API_KEY"

# Fixed, distinctive prefixes real providers issue - each one is close to
# self-validating (the prefix + length essentially IS the format), similar
# to how PA+7-digits self-identifies as a passport number. No checksum
# exists for any of these; a match on prefix+length is the only signal
# there is.
_KNOWN_PREFIXES = [
    (r"AKIA[0-9A-Z]{16}", "aws_access_key"),
    (r"ASIA[0-9A-Z]{16}", "aws_temp_access_key"),
    (r"ghp_[0-9A-Za-z]{36}", "github_token"),
    (r"gho_[0-9A-Za-z]{36}", "github_oauth_token"),
    (r"AIza[0-9A-Za-z_-]{35}", "google_api_key"),
    (r"sk_live_[0-9A-Za-z]{24,}", "stripe_secret_key"),
    (r"sk-[0-9A-Za-z]{20,}", "generic_sk_key"),
    (r"xox[baprs]-[0-9A-Za-z-]{10,}", "slack_token"),
]
_KNOWN_PATTERN = re.compile(r"\b(?:" + "|".join(p for p, _ in _KNOWN_PREFIXES) + r")\b")

# Fallback for a labeled-but-unrecognized-format secret ("api_key: <opaque
# value>") - weaker signal than a recognized prefix, since the value itself
# isn't independently distinctive the way AKIA.../ghp_... is.
_LABELED_PATTERN = re.compile(
    r"\b(?:api[_\s-]?key|secret[_\s-]?key|access[_\s-]?token|auth[_\s-]?token)\s*[:=]\s*"
    r"['\"]?([A-Za-z0-9_\-]{16,64})['\"]?",
    re.IGNORECASE,
)


def detect(text: str) -> List[Match]:
    matches = []
    for m in _KNOWN_PATTERN.finditer(text):
        matches.append(
            Match(
                detector=NAME,
                text=m.group(),
                start=m.start(),
                end=m.end(),
                confidence=Confidence.HIGH,
                metadata={"kind": "known_prefix"},
            )
        )

    for m in _LABELED_PATTERN.finditer(text):
        start, end = m.start(1), m.end(1)
        if any(match.start == start and match.end == end for match in matches):
            continue
        matches.append(
            Match(
                detector=NAME,
                text=m.group(1),
                start=start,
                end=end,
                confidence=Confidence.MEDIUM,
                metadata={"kind": "labeled_generic"},
            )
        )
    return matches
