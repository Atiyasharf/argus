from dataclasses import dataclass
from typing import List

import re2

from .base import Confidence, Match

# User-supplied regex is a real ReDoS vector: a pattern like `(a+)+$` run
# against attacker- or accident-crafted input can take exponential time
# under Python's stdlib `re` (backtracking engine), hanging a worker
# indefinitely. Every OTHER detector in this package uses stdlib `re`
# because its pattern is developer-authored and reviewed - that trust
# doesn't extend to patterns a user typed into a form. RE2 (Google's
# regex engine, BSD-3-licensed, `google-re2` on PyPI) guarantees linear-time
# matching by construction - it can't backtrack at all, so a pathological
# pattern simply can't blow up, verified directly: `(a+)+$` against 40 "a"s
# compiles and searches in ~0ms under RE2 (would be exponential under `re`).
# The tradeoff: RE2 doesn't support backreferences or lookahead/lookbehind
# (the constructs that make ReDoS possible in the first place) - a
# deliberate safety restriction, not a missing feature, and it's the same
# restriction every custom pattern is validated against at creation time
# (`validate_pattern`), not just at scan time, so a bad pattern is rejected
# immediately instead of failing later mid-scan.

_MAX_PATTERN_LENGTH = 200


class InvalidPattern(ValueError):
    """Raised by validate_pattern() - the message is shown directly to the
    user in the dashboard, so it should explain what's wrong in plain terms."""


@dataclass(frozen=True)
class CustomPatternDef:
    name: str
    pattern: str
    confidence: Confidence


def validate_pattern(pattern: str) -> None:
    """Compiles `pattern` under the exact engine (RE2) it will run under at
    scan time. Call this when a pattern is created/edited, before it's ever
    persisted - a pattern that fails here would otherwise silently match
    nothing forever (or, if validated against stdlib `re` instead, could
    pass validation but still be a ReDoS risk once actually run under RE2's
    restrictions, or vice versa)."""
    if not pattern.strip():
        raise InvalidPattern("Pattern cannot be empty")
    if len(pattern) > _MAX_PATTERN_LENGTH:
        raise InvalidPattern(f"Pattern is too long (max {_MAX_PATTERN_LENGTH} characters)")
    try:
        re2.compile(pattern)
    except re2.error as exc:
        # re2's own exception carries its message as raw bytes (from the C++
        # layer), not str - decode it so it doesn't show up as `b'...'` in
        # the error the user actually sees in the dashboard.
        reason = exc.args[0].decode("utf-8", errors="replace") if exc.args else str(exc)
        raise InvalidPattern(
            f"Not a valid pattern: {reason}. Note: lookahead/lookbehind and backreferences "
            "aren't supported - they're exactly what makes a regex vulnerable to "
            "catastrophic slowdown on certain input, which every custom pattern here "
            "is deliberately protected against."
        ) from exc


def detect_custom(text: str, patterns: List[CustomPatternDef]) -> List[Match]:
    """Mirrors every other detector's `detect(text) -> list[Match]` shape,
    but takes the pattern definitions as a parameter rather than having them
    hardcoded at import time - these come from the database (user-managed),
    not from code, so `engine/detectors/__init__.py` loads them per-request
    and passes them in rather than this module reaching into the database
    itself (keeps `engine/` free of any direct DB dependency, same
    separation the rest of this package already has from `api/`)."""
    matches: List[Match] = []
    for definition in patterns:
        try:
            compiled = re2.compile(definition.pattern)
        except re2.error:
            # Already validated at creation time (validate_pattern) - this
            # only guards against a pattern that somehow got persisted
            # invalid (e.g. a manual DB edit), so a single bad pattern
            # doesn't take the whole scan down.
            continue
        for m in compiled.finditer(text):
            matches.append(
                Match(
                    detector=definition.name,
                    text=m.group(),
                    start=m.start(),
                    end=m.end(),
                    confidence=definition.confidence,
                    metadata={"kind": "custom_pattern"},
                )
            )
    return matches
