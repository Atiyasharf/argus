import io
import re
from pathlib import PurePosixPath
from typing import FrozenSet

import docx
import openpyxl
import pypdf
import pytesseract
from PIL import Image

# A number that's too wide for a narrow PDF table column doesn't get
# truncated - the PDF's own layout engine wraps it across two or more
# visual lines *within the same cell*, at PDF-creation time. pypdf then
# faithfully reports each wrapped line as its own line of extracted text,
# breaking every one of CNIC/NTN/IBAN/PASSPORT/MOBILE_PK's regexes (none
# tolerate an embedded newline) - and CNIC/IBAN/PASSPORT, which all require
# a specific non-digit character (a dash, "PK", "PA") at a fixed position,
# fail *completely* once broken. NTN's bare-digit pattern is the one
# exception: with nothing else clearly delimiting where a wrapped fragment
# ends, any surviving 7-consecutive-digit run - including the tail of some
# other field that broke mid-number, like an IBAN's last 7 digits landing
# alone on their own line - can still coincidentally match it. That's the
# reported bug: a PDF full of un-scannable wrapped CNICs/IBANs/Passports
# reads as if it only contained a string of low-confidence NTNs, because
# NTN is the only detector loose enough to survive the wrapping at all.
#
# This can't be fixed by "extracting better" - the wrap already happened
# when the PDF was created; the unwrapped original text was never encoded
# in the file. The best available fix is a text-level heuristic: rejoin a
# LINE BREAK that sits directly between two digits, or between a digit and
# a dash, on the theory that a real sentence or a genuinely separate field
# boundary is rarely digit-or-dash on BOTH sides of a line break, while a
# wrapped number always is.
#
# Deliberately anchored on an actual newline, not "any whitespace" - an
# earlier version of this matched bare spaces too, which silently corrupted
# ordinary same-line, space-separated table rows: a CNIC column immediately
# followed by an NTN column on one visual line (never wrapped at all) got
# its separating space eaten the same way a genuine wrap point would,
# destroying the CNIC match and garbling the NTN one. Real PDFs render
# same-line content with spaces, not embedded newlines, so requiring a
# newline in the gap fixes that regression without losing the original
# wrapped-line recovery.
#
# It's still a heuristic, not a fix with a correctness proof: two genuinely
# separate all-digit fields sitting back-to-back across an actual wrapped
# line break, with no other separator (e.g. a CNIC column immediately
# followed by an NTN column, both wrapped, with nothing letter-like between
# them) can still get incorrectly joined into one unmatched blob - see
# test_pdf_adjacent_alldigit_fields_can_still_merge for that known,
# deliberately-not-silently-hidden limitation. Verified against a real
# reported case: this recovers Passport/IBAN/mobile numbers that were
# previously lost completely, at the cost of not always recovering two
# immediately-adjacent all-digit fields that wrapped across the same line
# break.
_WRAPPED_DIGIT_GAP = re.compile(r"(?<=[\d-])[ \t]*\n[ \t\n]*(?=[\d-])")


def _rejoin_wrapped_digit_runs(text: str) -> str:
    return _WRAPPED_DIGIT_GAP.sub("", text)

# .xls (the legacy pre-2007 binary Excel format) and .doc (the legacy
# pre-2007 binary Word format) are deliberately not included - .xlsx/.docx
# have been the defaults for two decades, and the legacy formats would each
# need an entirely separate library (xlrd, and something like antiword/
# textract for .doc - the latter pulls in GPL-licensed tools in places) with
# its own license/maintenance status to verify, for formats that are now
# rare in practice. Image formats other than .png (e.g. .jpg) aren't wired
# up yet either - not a licensing concern like the legacy formats, just not
# asked for yet; adding one is a single line once it is.
SUPPORTED_EXTENSIONS: FrozenSet[str] = frozenset({".txt", ".csv", ".xlsx", ".docx", ".pdf", ".png"})


def _extract_xlsx_text(filename: str, content: bytes) -> str:
    """Every cell's value, across every sheet, space-joined per row and
    newline-joined per row - matches how .csv is already treated (the raw
    bytes decoded as one flat text blob, not parsed into structured
    row/column data the way engine/connectors/db.py's scan_table is).
    Keeping file scans at this fidelity level, consistent across every
    supported file type, means extract_text's `str` contract - and every
    caller of it in api/main.py and api/tasks.py - needs no changes.

    data_only=True reads each cell's last-computed value rather than its
    formula source - a formula string like "=A1&A2" is never itself
    sensitive, but what it evaluates to might be. read_only=True streams
    the workbook instead of loading it fully into memory, same reasoning
    as db_connector's row-at-a-time scanning.
    """
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as an Excel workbook: {exc}") from exc

    try:
        lines = []
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                cells = [str(value) for value in row if value is not None]
                if cells:
                    lines.append(" ".join(cells))
        return "\n".join(lines)
    finally:
        workbook.close()


def _extract_docx_text(filename: str, content: bytes) -> str:
    """Every paragraph's text, plus every table cell's text (Word documents
    routinely carry sensitive data in tables - forms, invoices - not just
    prose paragraphs). Same flat-text-blob fidelity as every other
    connector here; headers/footers and embedded images' text are not
    extracted (python-docx itself has no OCR - see the .png connector for
    that separately)."""
    try:
        document = docx.Document(io.BytesIO(content))
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as a Word document: {exc}") from exc

    lines = [p.text for p in document.paragraphs if p.text]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text for cell in row.cells if cell.text]
            if cells:
                lines.append(" ".join(cells))
    return "\n".join(lines)


def _extract_pdf_text(filename: str, content: bytes) -> str:
    """Text-LAYER extraction only, via pypdf. A PDF that's actually a scan
    or photo with no embedded text layer will yield little or no text -
    that's not a bug to fix here, it's the same fundamental gap the .png
    connector's OCR exists to cover, and OCR-ing PDF pages (rendering each
    page to an image first) is a materially bigger dependency than reading
    text a PDF already carries, so it's out of scope for this pass.
    """
    try:
        reader = pypdf.PdfReader(io.BytesIO(content))
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as a PDF: {exc}") from exc

    if reader.is_encrypted:
        # Some "encrypted" PDFs use an empty owner password and still open
        # fine - only reject if that empty-password attempt genuinely fails.
        try:
            decrypted = reader.decrypt("")
        except Exception:
            decrypted = 0
        if not decrypted:
            raise ValueError(f"'{filename}' is password-protected - cannot extract text without the password")

    lines = []
    for page in reader.pages:
        text = (page.extract_text() or "").strip()
        if text:
            lines.append(text)
    return _rejoin_wrapped_digit_runs("\n".join(lines))


def _extract_png_text(filename: str, content: bytes) -> str:
    """OCR via Tesseract, through the pytesseract wrapper. Requires the
    `tesseract` binary at runtime (installed via apt-get in
    deploy/api.Dockerfile, NOT a pip package - pytesseract only wraps the
    CLI, it isn't an OCR engine itself). Best-effort text recognition, not
    lossless extraction like every other connector here - accuracy depends
    on image resolution, contrast, and font/handwriting, so a PNG scan
    finding nothing is weaker evidence of "nothing sensitive here" than the
    same result from a text-layer format.
    """
    try:
        image = Image.open(io.BytesIO(content))
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as a PNG image: {exc}") from exc

    try:
        return pytesseract.image_to_string(image)
    except pytesseract.TesseractNotFoundError as exc:
        raise ValueError("Tesseract OCR is not installed on this server - PNG scanning is unavailable") from exc


_EXTRACTORS = {
    ".xlsx": _extract_xlsx_text,
    ".docx": _extract_docx_text,
    ".pdf": _extract_pdf_text,
    ".png": _extract_png_text,
}


def extract_text(filename: str, content: bytes) -> str:
    """Decode an uploaded file's bytes to text for scanning.

    Plain-text formats (.txt/.csv) are decoded directly; .xlsx/.docx/.pdf/
    .png each have dedicated extraction (see the functions above). Other
    binary formats (legacy .doc/.xls, non-PNG images) still aren't
    supported - see the SUPPORTED_EXTENSIONS comment for why.
    """
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise ValueError(f"Unsupported file type '{suffix or filename}'. Supported: {supported}")
    extractor = _EXTRACTORS.get(suffix)
    if extractor is not None:
        return extractor(filename, content)
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Could not decode '{filename}' as UTF-8 text") from exc
