"""Fail the build if an installed dependency is GPL or AGPL licensed.

Argus ships under Apache 2.0, so copyleft dependencies (GPL/AGPL) aren't
allowed - LGPL is fine since it permits dynamic linking. Run after
installing the project's dependencies (see `make check-licenses`).
"""

import sys
from importlib import metadata


def _license_strings(dist: metadata.Distribution) -> str:
    # Three places a package can declare its license, and a package only
    # needs to use one of them - checking just the first two silently lets
    # anything declared only via License-Expression through unexamined.
    # Found while adding pypdf/Pillow for the document/image connectors:
    # both declare via PEP 639's License-Expression field only, leaving
    # their legacy License field and Classifier list empty - a GPL/AGPL
    # dependency using the same newer-only style would have passed this
    # check silently before this fix, not because it was verified safe,
    # but because it was never actually read.
    license_field = dist.metadata.get("License", "") or ""
    license_expression = dist.metadata.get("License-Expression", "") or ""
    classifiers = dist.metadata.get_all("Classifier") or []
    license_classifiers = [c for c in classifiers if c.startswith("License ::")]
    return " ".join([license_field, license_expression, *license_classifiers])


def _is_disallowed(license_text: str) -> bool:
    text = license_text.upper()
    if "AGPL" in text:
        return True
    if "LGPL" in text:
        return False
    return "GPL" in text


def main() -> int:
    violations = []
    distributions = list(metadata.distributions())
    for dist in distributions:
        name = dist.metadata.get("Name", "unknown")
        license_text = _license_strings(dist)
        if _is_disallowed(license_text):
            violations.append((name, license_text.strip() or "unknown"))

    if violations:
        print("Disallowed (GPL/AGPL) dependencies found:")
        for name, license_text in violations:
            print(f"  - {name}: {license_text}")
        return 1

    print(f"License check passed ({len(distributions)} packages scanned, no GPL/AGPL found).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
