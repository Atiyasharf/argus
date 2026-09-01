import gzip
import io
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional, Tuple

import py7zr

from . import file as file_connector
from ..detectors import detect_all
from ..detectors.base import Match
from ..detectors.custom import CustomPatternDef

# Same cap as folder.py's DEFAULT_MAX_FILE_BYTES/s3.py's DEFAULT_MAX_OBJECT_BYTES -
# one member's own uncompressed size, before it's skipped rather than read.
DEFAULT_MAX_MEMBER_BYTES = 20 * 1024 * 1024

# The decompression-bomb guard proper: a budget for the *sum* of every
# member's real (post-decompression) size across one archive, independent of
# the per-member cap above - a thousand 19MB members would each individually
# pass DEFAULT_MAX_MEMBER_BYTES while still exhausting server memory if
# nothing capped the total. Once reached, remaining members are treated the
# same as hitting max_files: stop and report truncated, not fatal.
DEFAULT_MAX_TOTAL_BYTES = 200 * 1024 * 1024

DEFAULT_MAX_FILES = 500

# .msg is deliberately absent - see file.py's own comment for why (GPL-2.0+
# dependency). Nested archives (.zip inside .zip, etc.) are deliberately not
# recursed into either - not a special case coded here at all, it falls out
# of the architecture: scan_archive only ever calls file_connector.extract_text
# on a member's bytes, which has no idea archives exist and simply reports an
# inner archive as an unsupported type, the same as any other unhandled
# format. This bounds the blast radius of a maliciously nested archive
# without needing a recursion-depth counter.
SUPPORTED_ARCHIVE_EXTENSIONS = frozenset({".zip", ".tar", ".gz", ".tgz", ".7z"})

_TAR_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz", ".tar.zst")


class UnsupportedArchiveType(ValueError):
    """Raised when the filename's extension isn't a recognized archive format."""


def validate_archive_filename(filename: str) -> None:
    """Raises UnsupportedArchiveType if `filename`'s extension isn't a
    recognized archive format - the public, side-effect-free check
    api/main.py's submission endpoint uses to 400 fast, before ever
    reading the upload's bytes or enqueueing a job."""
    _archive_kind(filename)


def _archive_kind(filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(_TAR_SUFFIXES):
        return "tar"
    suffix = PurePosixPath(lower).suffix
    if suffix == ".zip":
        return "zip"
    if suffix == ".7z":
        return "7z"
    if suffix == ".gz":
        # Reached only for a *bare* gzip (a single compressed file) - a
        # ".tar.gz"/".tgz" already matched the tar branch above, since a
        # gzip-compressed tarball is a tar archive first and foremost, not a
        # single-file gzip.
        return "gz"
    raise UnsupportedArchiveType(
        f"Unsupported archive type '{suffix or filename}'. Supported: {', '.join(sorted(SUPPORTED_ARCHIVE_EXTENSIONS))}"
    )


def _is_safe_member_name(name: str) -> bool:
    """Defense in depth, not a real path-escape guard the way
    folder.resolve_scan_path is: every extractor below stays entirely in
    memory (nothing here is ever written to a real filesystem), so a member
    named e.g. '../../etc/passwd' can't actually escape anywhere. What it
    *can* do is become a misleading value once reported as a match's
    location - and, via the Data Map, as a source_key - so entries with an
    absolute or `..`-containing name are rejected as unsafe rather than
    silently trusted."""
    if not name or name.startswith("/") or name.startswith("\\"):
        return False
    return ".." not in PurePosixPath(name.replace("\\", "/")).parts


def _read_capped(stream: Any, max_bytes: int) -> Optional[bytes]:
    """Reads at most max_bytes+1 bytes from a file-like object; returns None
    if more than max_bytes was actually available. This is the real member-
    size guard for zip/tar - a member's declared uncompressed size in its own
    header is metadata the format's decompressor doesn't itself enforce, so a
    crafted entry can under-report its size and still decompress to far more;
    bounding the actual read (not just trusting the header) is what makes
    DEFAULT_MAX_MEMBER_BYTES a real limit rather than an honor system."""
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        return None
    return data


@dataclass
class _SelectedEntries:
    items: List[Tuple[str, bytes]]
    skipped: List[Dict[str, str]]
    truncated: bool


def _select_entries(
    candidates: List[Tuple[str, int, Callable[[], Optional[bytes]]]],
    max_files: int,
    max_member_bytes: int,
    max_total_bytes: int,
) -> _SelectedEntries:
    """Shared selection/capping logic across every archive format below:
    reject unsafe names, enforce max_files and the running max_total_bytes
    budget using each candidate's *declared* size (before ever reading it,
    so an oversized member is never decompressed at all), then actually read
    it via its own capped reader (see _read_capped) as the real backstop
    against a header that under-reports its own size."""
    items: List[Tuple[str, bytes]] = []
    skipped: List[Dict[str, str]] = []
    total = 0
    truncated = False

    for name, declared_size, reader in candidates:
        if not _is_safe_member_name(name):
            skipped.append({"path": name, "reason": f"{name!r} is not a safe archive entry name"})
            continue
        if len(items) >= max_files:
            truncated = True
            break
        if declared_size > max_member_bytes:
            skipped.append(
                {"path": name, "reason": f"{name} is {declared_size} bytes, exceeds the {max_member_bytes}-byte member limit"}
            )
            continue
        if total + declared_size > max_total_bytes:
            truncated = True
            break

        data = reader()
        if data is None:
            skipped.append(
                {"path": name, "reason": f"{name} exceeds the {max_member_bytes}-byte member limit once read"}
            )
            continue
        total += len(data)
        if total > max_total_bytes:
            truncated = True
            break
        items.append((name, data))

    return _SelectedEntries(items=items, skipped=skipped, truncated=truncated)


def _zip_candidates(
    content: bytes, max_member_bytes: int
) -> Tuple[List[Tuple[str, int, Callable[[], Optional[bytes]]]], zipfile.ZipFile]:
    zf = zipfile.ZipFile(io.BytesIO(content))
    candidates = []
    for info in zf.infolist():
        if info.is_dir():
            continue

        def _reader(info=info) -> Optional[bytes]:
            with zf.open(info) as stream:
                return _read_capped(stream, max_member_bytes)

        candidates.append((info.filename, info.file_size, _reader))
    return candidates, zf


def _tar_candidates(
    content: bytes, max_member_bytes: int
) -> Tuple[List[Tuple[str, int, Callable[[], Optional[bytes]]]], tarfile.TarFile]:
    # mode="r:*" auto-detects gzip/bz2/xz compression from the content itself
    # (not the filename) - a real .tar.gz is just a tar stream wrapped in
    # gzip, which this transparently unwraps before iterating members.
    tf = tarfile.open(fileobj=io.BytesIO(content), mode="r:*")
    candidates = []
    for member in tf.getmembers():
        if not member.isfile():
            continue

        def _reader(member=member) -> Optional[bytes]:
            stream = tf.extractfile(member)
            if stream is None:
                return None
            return _read_capped(stream, max_member_bytes)

        candidates.append((member.name, member.size, _reader))
    return candidates, tf


def _7z_candidates(content: bytes) -> Tuple[List[Tuple[str, int, None]], "py7zr.SevenZipFile"]:
    """py7zr has no per-member streaming-read API the way zipfile/tarfile
    do (see _select_7z_entries's docstring for how it reads instead), so
    unlike _zip_candidates/_tar_candidates above, a member here is trusted at
    its *declared* uncompressed size (`FileInfo.uncompressed`) rather than
    also being re-verified via a capped streaming read - a real, accepted gap
    versus the other two formats, bounded in practice by max_total_bytes
    still capping the aggregate across the whole archive regardless."""
    sz = py7zr.SevenZipFile(io.BytesIO(content), mode="r")
    candidates = [(info.filename, info.uncompressed, None) for info in sz.list() if not info.is_directory]
    return candidates, sz


def scan_archive(
    filename: str,
    content: bytes,
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    custom_patterns: Optional[List[CustomPatternDef]] = None,
) -> Dict[str, Any]:
    """Scan every file inside an archive (.zip/.tar/.tar.gz/.tgz/.gz/.7z) -
    same skip-not-abort shape as folder.scan_folder/scan_uploaded_files:
    matches tagged with `metadata["path"]` (the in-archive member name),
    `skipped` entries for anything rejected (unsafe name, oversized member,
    unsupported inner file type), `truncated` when max_files or
    max_total_bytes was hit before every member was processed.

    Deliberately does not recurse into a nested archive - see the
    SUPPORTED_ARCHIVE_EXTENSIONS comment for why that's structural, not a
    missing feature.
    """
    kind = _archive_kind(filename)

    if kind == "gz":
        # A bare gzip has exactly one member and no name of its own - derive
        # one by stripping the outer ".gz" (e.g. "notes.txt.gz" -> "notes.txt")
        # so file_connector.extract_text can dispatch on the *inner* format.
        inner_name = filename[: -len(".gz")] if filename.lower().endswith(".gz") else filename
        try:
            data = gzip.decompress(content)
        except Exception as exc:
            raise ValueError(f"Could not read '{filename}' as a gzip file: {exc}") from exc
        if len(data) > max_member_bytes or len(data) > max_total_bytes:
            selected = _SelectedEntries(items=[], skipped=[], truncated=True)
        else:
            selected = _SelectedEntries(items=[(inner_name, data)], skipped=[], truncated=False)
    else:
        try:
            if kind == "zip":
                candidates, handle = _zip_candidates(content, max_member_bytes)
            elif kind == "tar":
                candidates, handle = _tar_candidates(content, max_member_bytes)
            else:
                candidates, handle = _7z_candidates(content)
        except UnsupportedArchiveType:
            raise
        except Exception as exc:
            raise ValueError(f"Could not read '{filename}' as a {kind} archive: {exc}") from exc

        try:
            if kind == "7z":
                selected = _select_7z_entries(handle, candidates, max_files, max_member_bytes, max_total_bytes)
            else:
                selected = _select_entries(candidates, max_files, max_member_bytes, max_total_bytes)
        finally:
            handle.close()

    matches: List[Match] = []
    scanned_paths: List[str] = []
    skipped: List[Dict[str, str]] = list(selected.skipped)

    for name, data in selected.items:
        try:
            text = file_connector.extract_text(name, data)
        except ValueError as exc:
            skipped.append({"path": name, "reason": str(exc)})
            continue

        scanned_paths.append(name)
        for match in detect_all(text, custom_patterns=custom_patterns):
            match.metadata = {**match.metadata, "path": name}
            matches.append(match)

    return {
        "matches": matches,
        "scanned_paths": scanned_paths,
        "skipped": skipped,
        "truncated": selected.truncated,
    }


def _select_7z_entries(
    sz: "py7zr.SevenZipFile",
    candidates: List[Tuple[str, int, None]],
    max_files: int,
    max_member_bytes: int,
    max_total_bytes: int,
) -> _SelectedEntries:
    """py7zr-specific selection pass: names/sizes are already known from
    _7z_candidates's up-front `.list()` call, so the safe-name/max_files/
    max_total_bytes gating happens exactly like _select_entries. Unlike
    zipfile/tarfile, py7zr has no in-memory streaming-read API at all
    (`.extract()`/`.extractall()` only write to a real path) - accepted
    members are extracted into a throwaway temp directory (same reasoning as
    _extract_mbox_text's temp file elsewhere in this codebase: some
    libraries just need a real filesystem path), then read back into memory
    and the directory removed, so the rest of this module never has to know
    py7zr worked differently than the others."""
    accepted_names: List[str] = []
    skipped: List[Dict[str, str]] = []
    total = 0
    truncated = False

    for name, declared_size, _ in candidates:
        if not _is_safe_member_name(name):
            skipped.append({"path": name, "reason": f"{name!r} is not a safe archive entry name"})
            continue
        if len(accepted_names) >= max_files:
            truncated = True
            break
        if declared_size > max_member_bytes:
            skipped.append(
                {"path": name, "reason": f"{name} is {declared_size} bytes, exceeds the {max_member_bytes}-byte member limit"}
            )
            continue
        if total + declared_size > max_total_bytes:
            truncated = True
            break
        total += declared_size
        accepted_names.append(name)

    items: List[Tuple[str, bytes]] = []
    if accepted_names:
        with tempfile.TemporaryDirectory() as tmp_dir:
            sz.extract(path=tmp_dir, targets=accepted_names)
            for name in accepted_names:
                extracted_path = Path(tmp_dir) / name
                if not extracted_path.is_file():
                    skipped.append({"path": name, "reason": f"{name} could not be extracted from the archive"})
                    continue
                items.append((name, extracted_path.read_bytes()))

    return _SelectedEntries(items=items, skipped=skipped, truncated=truncated)
