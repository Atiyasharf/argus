import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import file as file_connector
from ..detectors import detect_all
from ..detectors.base import Match
from ..detectors.custom import CustomPatternDef

DEFAULT_MAX_FILE_BYTES = 20 * 1024 * 1024  # same cap as s3.py's DEFAULT_MAX_OBJECT_BYTES
DEFAULT_MAX_FILES = 500  # per folder scan, before the caller has to page or narrow the subpath

# Directories no real scan request is ever actually asking to see the inside
# of - a VCS metadata folder, dependency/venv trees, bytecode caches. Every
# real file-walking tool (git itself via a default .gitignore, ripgrep, ...)
# treats these the same way. Skipping them isn't just tidiness: `.git` in
# particular can hold thousands of small objects that sort alphabetically
# before most real filenames, which would otherwise silently burn the entire
# `max_files` budget on git internals before a single real document was ever
# reached.
_SKIP_DIR_NAMES = {".git", "node_modules", "__pycache__", ".venv", "venv"}


class PathEscapesRoot(ValueError):
    """Raised when a caller-supplied subpath would resolve outside
    LOCAL_SCAN_ROOT - via `..`, an absolute path, or a symlink. Never exposes
    the actual resolved path in its message, only the caller's own input -
    the server's real filesystem layout isn't the caller's business."""


def resolve_scan_path(root: str, subpath: str) -> Path:
    """The one safety boundary every function below goes through before
    touching the filesystem. `subpath` is always treated as relative to
    `root`, even if it looks absolute (a leading slash is stripped, not
    honored) - `Path.resolve()` then collapses any `..` and symlinks, and the
    result is checked to still be *inside* `root` before it's trusted."""
    root_resolved = Path(root).resolve(strict=True)
    candidate = (root_resolved / subpath.lstrip("/\\")).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        raise PathEscapesRoot(f"{subpath!r} resolves outside the configured scan root") from None
    return candidate


def list_files(root: str, subpath: str = "", *, max_files: int = DEFAULT_MAX_FILES) -> Tuple[List[str], bool]:
    """Returns (relative file paths under subpath, truncated) - mirrors
    s3.list_object_keys's (keys, truncated) shape. Walks subdirectories in
    sorted order (deterministic across runs, and so the same files are kept
    across two truncated calls); skips `_SKIP_DIR_NAMES` and anything that
    isn't a regular file (sockets, devices, broken symlinks)."""
    root_resolved = Path(root).resolve(strict=True)
    base = resolve_scan_path(root, subpath)
    if not base.is_dir():
        raise ValueError(f"{subpath!r} is not a directory under the configured scan root")

    paths: List[str] = []
    truncated = False
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIR_NAMES)
        for name in sorted(filenames):
            full = Path(dirpath) / name
            if not full.is_file():
                continue
            if len(paths) >= max_files:
                truncated = True
                break
            # .as_posix(), not str() - always forward slashes regardless of
            # host OS, matching every other "path" in this codebase (S3 keys,
            # ...). Without this, a scan run on Windows would return
            # backslash-separated paths that then don't match what a caller
            # searching by path (or a Linux-deployed worker) would expect.
            paths.append(full.relative_to(root_resolved).as_posix())
        if truncated:
            break
    return paths, truncated


def fetch_file_text(root: str, relative_path: str, *, max_bytes: int = DEFAULT_MAX_FILE_BYTES) -> str:
    full = resolve_scan_path(root, relative_path)
    if not full.is_file():
        raise ValueError(f"{relative_path!r} is not a file")
    size = full.stat().st_size
    if size > max_bytes:
        raise ValueError(f"{relative_path} is {size} bytes, exceeds the {max_bytes}-byte scan limit")
    return file_connector.extract_text(full.name, full.read_bytes())


def scan_folder(
    root: str,
    subpath: str = "",
    *,
    max_files: int = DEFAULT_MAX_FILES,
    custom_patterns: Optional[List[CustomPatternDef]] = None,
) -> Dict[str, Any]:
    """Scan every file under `subpath` (relative to `root`). A per-file
    failure (unsupported type, too large, unreadable) is skipped rather than
    aborting the whole scan - mirrors s3.scan_prefix exactly, down to the
    returned dict's shape (`skipped` entries use `path` instead of `key`)."""
    paths, truncated = list_files(root, subpath, max_files=max_files)

    matches: List[Match] = []
    scanned_paths: List[str] = []
    skipped: List[Dict[str, str]] = []

    for rel_path in paths:
        try:
            text = fetch_file_text(root, rel_path)
        except ValueError as exc:
            skipped.append({"path": rel_path, "reason": str(exc)})
            continue

        scanned_paths.append(rel_path)
        for match in detect_all(text, custom_patterns=custom_patterns):
            match.metadata = {**match.metadata, "path": rel_path}
            matches.append(match)

    return {
        "matches": matches,
        "scanned_paths": scanned_paths,
        "skipped": skipped,
        "truncated": truncated,
    }


def _is_noise_path(rel_path: str) -> bool:
    """True if any directory segment of `rel_path` is one of _SKIP_DIR_NAMES -
    the browser-upload equivalent of list_files's `dirnames[:]` pruning.
    os.walk never even reports what's inside a pruned directory, so
    scan_uploaded_files matches that: a noise entry is dropped before
    max_files is applied, not counted as "skipped" (skipped implies a real
    candidate that failed, not something that was never a candidate)."""
    return any(part in _SKIP_DIR_NAMES for part in Path(rel_path).parts[:-1])


def scan_uploaded_files(
    files: List[Tuple[str, bytes]],
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    custom_patterns: Optional[List[CustomPatternDef]] = None,
) -> Dict[str, Any]:
    """scan_folder's browser-upload counterpart: `files` already arrived as
    (relative_path, content) pairs in the request - a <input webkitdirectory>
    folder selection - so there's no root/subpath and no PathEscapesRoot check
    here, since nothing on this server's filesystem is ever touched. Same
    per-item skip-not-abort behavior and return shape as scan_folder
    otherwise, so callers (the Celery task, the Data Map) don't need to know
    which source the files actually came from."""
    real_files = [(rel_path, data) for rel_path, data in files if not _is_noise_path(rel_path)]
    truncated = len(real_files) > max_files
    items = real_files[:max_files]

    matches: List[Match] = []
    scanned_paths: List[str] = []
    skipped: List[Dict[str, str]] = []

    for rel_path, data in items:
        if len(data) > max_file_bytes:
            skipped.append(
                {"path": rel_path, "reason": f"{rel_path} is {len(data)} bytes, exceeds the {max_file_bytes}-byte scan limit"}
            )
            continue
        try:
            text = file_connector.extract_text(rel_path, data)
        except ValueError as exc:
            skipped.append({"path": rel_path, "reason": str(exc)})
            continue

        scanned_paths.append(rel_path)
        for match in detect_all(text, custom_patterns=custom_patterns):
            match.metadata = {**match.metadata, "path": rel_path}
            matches.append(match)

    return {
        "matches": matches,
        "scanned_paths": scanned_paths,
        "skipped": skipped,
        "truncated": truncated,
    }
