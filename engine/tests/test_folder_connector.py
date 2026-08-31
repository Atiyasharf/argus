import pytest

from engine.connectors import folder


def _write(root, relative, content=b"hello"):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_resolve_scan_path_accepts_a_path_inside_root(tmp_path):
    (tmp_path / "sub").mkdir()
    resolved = folder.resolve_scan_path(str(tmp_path), "sub")
    assert resolved == (tmp_path / "sub").resolve()


def test_resolve_scan_path_rejects_dot_dot_escape(tmp_path):
    with pytest.raises(folder.PathEscapesRoot):
        folder.resolve_scan_path(str(tmp_path), "../../etc")


def test_resolve_scan_path_rejects_absolute_path_outside_root(tmp_path, tmp_path_factory):
    other = tmp_path_factory.mktemp("elsewhere")
    with pytest.raises(folder.PathEscapesRoot):
        folder.resolve_scan_path(str(tmp_path), str(other))


def test_resolve_scan_path_treats_leading_slash_as_relative_not_absolute(tmp_path):
    (tmp_path / "sub").mkdir()
    # "/sub" must resolve to <root>/sub, not the real filesystem root's "sub" -
    # a leading slash in the caller-supplied subpath is stripped, never honored.
    resolved = folder.resolve_scan_path(str(tmp_path), "/sub")
    assert resolved == (tmp_path / "sub").resolve()


def test_list_files_finds_nested_files(tmp_path):
    _write(tmp_path, "a.txt")
    _write(tmp_path, "sub/b.txt")
    paths, truncated = folder.list_files(str(tmp_path))
    assert set(paths) == {"a.txt", "sub/b.txt"}
    assert truncated is False


def test_list_files_skips_noise_directories(tmp_path):
    _write(tmp_path, "real.txt")
    _write(tmp_path, ".git/objects/junk")
    _write(tmp_path, "node_modules/pkg/index.js")
    paths, _ = folder.list_files(str(tmp_path))
    assert paths == ["real.txt"]


def test_list_files_reports_truncated_when_cap_reached(tmp_path):
    for i in range(5):
        _write(tmp_path, f"file{i}.txt")
    paths, truncated = folder.list_files(str(tmp_path), max_files=3)
    assert len(paths) == 3
    assert truncated is True


def test_list_files_rejects_non_directory_subpath(tmp_path):
    _write(tmp_path, "a.txt")
    with pytest.raises(ValueError, match="not a directory"):
        folder.list_files(str(tmp_path), "a.txt")


def test_fetch_file_text_reads_and_extracts(tmp_path):
    _write(tmp_path, "notes.txt", b"CNIC: 42101-1234567-1")
    text = folder.fetch_file_text(str(tmp_path), "notes.txt")
    assert "42101-1234567-1" in text


def test_fetch_file_text_rejects_oversized_file(tmp_path):
    _write(tmp_path, "big.txt", b"x" * 100)
    with pytest.raises(ValueError, match="exceeds"):
        folder.fetch_file_text(str(tmp_path), "big.txt", max_bytes=10)


def test_scan_folder_finds_matches_and_tags_path(tmp_path):
    _write(tmp_path, "customers/a.txt", b"Customer CNIC is 42101-1234567-1.")
    _write(tmp_path, "customers/b.txt", b"Nothing sensitive here.")
    result = folder.scan_folder(str(tmp_path))
    assert set(result["scanned_paths"]) == {"customers/a.txt", "customers/b.txt"}
    assert result["skipped"] == []
    assert result["truncated"] is False
    cnic_matches = [m for m in result["matches"] if m.detector == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0].metadata["path"] == "customers/a.txt"


def test_scan_folder_skips_unsupported_extension_and_scans_rest(tmp_path):
    _write(tmp_path, "readable.txt", b"Customer CNIC is 42101-1234567-1.")
    _write(tmp_path, "legacy.doc", b"not actually a doc file")
    result = folder.scan_folder(str(tmp_path))
    assert "readable.txt" in result["scanned_paths"]
    assert any(s["path"] == "legacy.doc" for s in result["skipped"])
    assert any(m.detector == "CNIC" for m in result["matches"])


def test_scan_folder_respects_subpath(tmp_path):
    _write(tmp_path, "customers/a.txt", b"Customer CNIC is 42101-1234567-1.")
    _write(tmp_path, "other/b.txt", b"Customer CNIC is 42101-1234567-1.")
    result = folder.scan_folder(str(tmp_path), "customers")
    assert result["scanned_paths"] == ["customers/a.txt"]


def test_scan_uploaded_files_finds_matches_and_tags_path():
    files = [
        ("customers/a.txt", b"Customer CNIC is 42101-1234567-1."),
        ("customers/b.txt", b"Nothing sensitive here."),
    ]
    result = folder.scan_uploaded_files(files)
    assert set(result["scanned_paths"]) == {"customers/a.txt", "customers/b.txt"}
    assert result["skipped"] == []
    assert result["truncated"] is False
    cnic_matches = [m for m in result["matches"] if m.detector == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0].metadata["path"] == "customers/a.txt"


def test_scan_uploaded_files_skips_unsupported_extension_and_scans_rest():
    files = [
        ("readable.txt", b"Customer CNIC is 42101-1234567-1."),
        ("legacy.doc", b"not actually a doc file"),
    ]
    result = folder.scan_uploaded_files(files)
    assert "readable.txt" in result["scanned_paths"]
    assert any(s["path"] == "legacy.doc" for s in result["skipped"])
    assert any(m.detector == "CNIC" for m in result["matches"])


def test_scan_uploaded_files_skips_oversized_file():
    files = [("big.txt", b"x" * 100)]
    result = folder.scan_uploaded_files(files, max_file_bytes=10)
    assert result["scanned_paths"] == []
    assert "exceeds" in result["skipped"][0]["reason"]


def test_scan_uploaded_files_drops_noise_paths_without_counting_them_skipped():
    files = [
        ("real.txt", b"hello"),
        (".git/objects/junk", b"junk"),
        ("node_modules/pkg/index.js", b"console.log(1)"),
    ]
    result = folder.scan_uploaded_files(files, max_files=1)
    assert result["scanned_paths"] == ["real.txt"]
    assert result["skipped"] == []
    assert result["truncated"] is False


def test_scan_uploaded_files_reports_truncated_when_cap_reached():
    files = [(f"file{i}.txt", b"hello") for i in range(5)]
    result = folder.scan_uploaded_files(files, max_files=3)
    assert len(result["scanned_paths"]) == 3
    assert result["truncated"] is True
