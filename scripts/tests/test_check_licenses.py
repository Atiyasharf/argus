import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.check_licenses import _is_disallowed, _license_strings  # noqa: E402


class _FakeMetadata:
    """Minimal stand-in for importlib.metadata.Distribution.metadata (an
    email.message.Message) - just enough of .get()/.get_all() to exercise
    _license_strings without needing a real installed package."""

    def __init__(self, license_field="", license_expression="", classifiers=None):
        self._fields = {"License": license_field, "License-Expression": license_expression}
        self._classifiers = classifiers or []

    def get(self, key, default=None):
        return self._fields.get(key) or default

    def get_all(self, key):
        return self._classifiers if key == "Classifier" else None


class _FakeDist:
    def __init__(self, **kwargs):
        self.metadata = _FakeMetadata(**kwargs)


def test_is_disallowed_flags_gpl():
    assert _is_disallowed("GPL-3.0") is True


def test_is_disallowed_flags_agpl():
    assert _is_disallowed("AGPL-3.0") is True


def test_is_disallowed_allows_lgpl():
    # LGPL permits dynamic linking - explicitly allowed even though the
    # string "GPL" is a substring of "LGPL".
    assert _is_disallowed("LGPL-2.1") is False


def test_is_disallowed_allows_permissive_licenses():
    for license_text in ["MIT", "BSD-3-Clause", "Apache-2.0", "MIT-CMU", ""]:
        assert _is_disallowed(license_text) is False


def test_license_strings_reads_legacy_license_field():
    dist = _FakeDist(license_field="MIT")
    assert "MIT" in _license_strings(dist)


def test_license_strings_reads_classifiers():
    dist = _FakeDist(classifiers=["License :: OSI Approved :: Apache Software License"])
    assert "Apache Software License" in _license_strings(dist)


def test_license_strings_reads_license_expression_field():
    # The real bug this covers: pypdf and Pillow declare their license only
    # via PEP 639's License-Expression field, with an empty legacy License
    # field and no License classifiers at all - before this field was read,
    # _license_strings would return an empty string for them regardless of
    # what they actually declared.
    dist = _FakeDist(license_expression="BSD-3-Clause")
    result = _license_strings(dist)
    assert "BSD-3-Clause" in result
    assert _is_disallowed(result) is False


def test_license_strings_combines_all_three_sources():
    dist = _FakeDist(
        license_field="",
        license_expression="AGPL-3.0-only",
        classifiers=["License :: OSI Approved :: MIT License"],
    )
    result = _license_strings(dist)
    # A package that also declares AGPL anywhere must still be caught, even
    # if a classifier elsewhere says something permissive.
    assert _is_disallowed(result) is True
