from pathlib import PurePosixPath
from typing import FrozenSet

SUPPORTED_EXTENSIONS: FrozenSet[str] = frozenset({".txt", ".csv"})


def extract_text(filename: str, content: bytes) -> str:
    """Decode an uploaded file's bytes to text for scanning.

    Only plain-text-extractable formats are supported for now; binary
    formats (PDF, DOCX, images) need dedicated extraction and are a
    later-phase connector.
    """
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise ValueError(f"Unsupported file type '{suffix or filename}'. Supported: {supported}")
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Could not decode '{filename}' as UTF-8 text") from exc
