import gzip
import io
import tarfile
import zipfile

import py7zr
import pytest

from engine.connectors import archive


def _build_zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _build_tar(files: dict, compression: str = "") -> bytes:
    buf = io.BytesIO()
    mode = f"w:{compression}" if compression else "w"
    with tarfile.open(fileobj=buf, mode=mode) as tf:
        for name, content in files.items():
            data = content.encode() if isinstance(content, str) else content
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _build_7z(files: dict) -> bytes:
    buf = io.BytesIO()
    with py7zr.SevenZipFile(buf, "w") as sz:
        for name, content in files.items():
            data = content.encode() if isinstance(content, str) else content
            sz.writef(io.BytesIO(data), name)
    return buf.getvalue()


def test_extracts_matches_from_zip_across_multiple_members():
    content = _build_zip(
        {
            "customers/a.txt": "Customer CNIC is 42101-1234567-1.",
            "customers/b.txt": "Nothing sensitive here.",
        }
    )
    result = archive.scan_archive("customers.zip", content)
    assert set(result["scanned_paths"]) == {"customers/a.txt", "customers/b.txt"}
    assert result["skipped"] == []
    assert result["truncated"] is False
    cnic_matches = [m for m in result["matches"] if m.detector == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0].metadata["path"] == "customers/a.txt"


def test_zip_skips_unsupported_member_type_and_scans_rest():
    content = _build_zip(
        {
            "readable.txt": "Customer CNIC is 42101-1234567-1.",
            "legacy.doc": "not actually a doc file",
        }
    )
    result = archive.scan_archive("bundle.zip", content)
    assert "readable.txt" in result["scanned_paths"]
    assert any(s["path"] == "legacy.doc" for s in result["skipped"])


def test_zip_skips_unsafe_member_name():
    content = _build_zip({"../../etc/passwd": "not really a passwd file"})
    result = archive.scan_archive("evil.zip", content)
    assert result["scanned_paths"] == []
    assert "not a safe archive entry name" in result["skipped"][0]["reason"]


def test_zip_skips_oversized_member():
    content = _build_zip({"big.txt": "x" * 100})
    result = archive.scan_archive("bundle.zip", content, max_member_bytes=10)
    assert result["scanned_paths"] == []
    assert "exceeds" in result["skipped"][0]["reason"]


def test_zip_reports_truncated_when_total_budget_exceeded():
    content = _build_zip({"a.txt": "Customer CNIC is 42101-1234567-1.", "b.txt": "y" * 1000})
    result = archive.scan_archive("bundle.zip", content, max_total_bytes=50)
    assert result["truncated"] is True


def test_zip_reports_truncated_when_max_files_exceeded():
    content = _build_zip({f"file{i}.txt": "hello" for i in range(5)})
    result = archive.scan_archive("bundle.zip", content, max_files=3)
    assert len(result["scanned_paths"]) == 3
    assert result["truncated"] is True


def test_zip_does_not_recurse_into_nested_archive():
    inner_zip = _build_zip({"a.txt": "Customer CNIC is 42101-1234567-1."})
    outer = _build_zip({"inner.zip": inner_zip, "plain.txt": "Nothing sensitive here."})
    result = archive.scan_archive("outer.zip", outer)
    assert "plain.txt" in result["scanned_paths"]
    assert any(s["path"] == "inner.zip" for s in result["skipped"])
    assert result["matches"] == []


def test_corrupt_zip_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        archive.scan_archive("broken.zip", b"this is not a real zip file")


def test_extracts_matches_from_plain_tar():
    content = _build_tar({"customers/a.txt": "Customer CNIC is 42101-1234567-1."})
    result = archive.scan_archive("bundle.tar", content)
    assert result["scanned_paths"] == ["customers/a.txt"]
    assert any(m.detector == "CNIC" for m in result["matches"])


def test_extracts_matches_from_tar_gz():
    content = _build_tar({"customers/a.txt": "Customer CNIC is 42101-1234567-1."}, compression="gz")
    result = archive.scan_archive("bundle.tar.gz", content)
    assert result["scanned_paths"] == ["customers/a.txt"]
    assert any(m.detector == "CNIC" for m in result["matches"])


def test_extracts_matches_from_tgz():
    content = _build_tar({"customers/a.txt": "Customer CNIC is 42101-1234567-1."}, compression="gz")
    result = archive.scan_archive("bundle.tgz", content)
    assert result["scanned_paths"] == ["customers/a.txt"]


def test_corrupt_tar_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        archive.scan_archive("broken.tar", b"this is not a real tar file")


def test_extracts_matches_from_bare_gz():
    content = gzip.compress(b"Customer CNIC is 42101-1234567-1.")
    result = archive.scan_archive("notes.txt.gz", content)
    assert result["scanned_paths"] == ["notes.txt"]
    assert any(m.detector == "CNIC" for m in result["matches"])


def test_corrupt_gz_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        archive.scan_archive("notes.txt.gz", b"this is not real gzip data")


def test_extracts_matches_from_7z():
    content = _build_7z(
        {
            "customers/a.txt": "Customer CNIC is 42101-1234567-1.",
            "customers/b.txt": "Nothing sensitive here.",
        }
    )
    result = archive.scan_archive("bundle.7z", content)
    assert set(result["scanned_paths"]) == {"customers/a.txt", "customers/b.txt"}
    cnic_matches = [m for m in result["matches"] if m.detector == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0].metadata["path"] == "customers/a.txt"


def test_7z_reports_truncated_when_max_files_exceeded():
    content = _build_7z({f"file{i}.txt": "hello" for i in range(5)})
    result = archive.scan_archive("bundle.7z", content, max_files=3)
    assert len(result["scanned_paths"]) == 3
    assert result["truncated"] is True


def test_7z_skips_oversized_member():
    content = _build_7z({"big.txt": "x" * 100})
    result = archive.scan_archive("bundle.7z", content, max_member_bytes=10)
    assert result["scanned_paths"] == []
    assert "exceeds" in result["skipped"][0]["reason"]


def test_gz_reports_truncated_when_oversized():
    content = gzip.compress(b"x" * 100)
    result = archive.scan_archive("big.txt.gz", content, max_member_bytes=10)
    assert result["scanned_paths"] == []
    assert result["truncated"] is True


def test_corrupt_7z_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        archive.scan_archive("broken.7z", b"this is not a real 7z file")


def test_unsupported_archive_extension_raises():
    with pytest.raises(archive.UnsupportedArchiveType, match="Unsupported archive type"):
        archive.scan_archive("notes.rar", b"whatever")
