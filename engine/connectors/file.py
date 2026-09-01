import email
import io
import mailbox
import os
import re
import tempfile
from email import policy as email_policy
from email.message import Message
from pathlib import PurePosixPath
from typing import FrozenSet

import docx
import openpyxl
import pypdf
import pytesseract
from odf import table as odf_table
from odf import teletype as odf_teletype
from odf import text as odf_text
from odf.opendocument import load as load_odf
from PIL import Image
from striprtf.striprtf import rtf_to_text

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
# in the file. The fix is shape-aware reconstruction: CNIC/NTN/PASSPORT/
# IBAN_PK each have a fixed total shape (an exact sequence of digit/letter/
# dash positions mirroring their real detector regex - see engine/detectors/
# {cnic,ntn,passport,iban_pk}.py), so for each one a "loose" version of that
# shape is built by allowing an optional LINE BREAK at every position in it.
# Matching the loose pattern against the raw extracted text finds a field's
# fragments even when they're split across several lines, and - because the
# match stops exactly at that field's own known length - it can't
# accidentally swallow a neighboring field's characters the way a
# length-unaware heuristic (e.g. "collapse any digit-adjacent newline,
# wherever it is") would. This is what recovers the previously-impossible
# case: a wrapped CNIC immediately followed by a wrapped NTN, with nothing
# letter-like between them - each loose pattern only ever claims exactly its
# own field's characters, so the CNIC/NTN boundary is never in question.
#
# MOBILE_PK deliberately has no loose pattern here: its own tight regex
# already uses `\s` (which matches `\n`) at every position where a wrap
# could plausibly land ("+92\s?", and `[-\s]?` between the digit groups), so
# a mobile number wrapped at one of those points already matches without any
# reconstruction - confirmed against the real reported case. The one gap
# this doesn't cover is a wrap landing mid-operator-code (e.g. between the
# leading "3" and the next 2 digits), which has no separator in the tight
# pattern at all; narrow enough, and rare enough in practice, to leave as a
# known, undocumented-elsewhere edge case rather than add a sixth pattern
# for.
#
# Anchored on an actual newline, not "any whitespace" - an earlier version
# matched bare spaces too, which silently corrupted ordinary same-line,
# space-separated table rows: a CNIC column immediately followed by an NTN
# column on one visual line (never wrapped at all) had its separating space
# eaten the same way a genuine wrap point would, destroying the CNIC match
# and garbling the NTN one. Real PDFs render same-line content with spaces,
# not embedded newlines, so requiring a newline in the gap fixes that
# regression without losing wrapped-line recovery.
#
# An earlier version of this fix also tried a blanket "collapse any
# digit-adjacent newline" fallback pass *after* this shape-aware pass, to
# catch anything without a dedicated shape. That actively broke the
# CNIC-immediately-followed-by-NTN case it was meant to help with: the
# shape-aware pass would correctly stop right at the end of the CNIC, but
# the blanket pass would then re-collapse the very newline the shape-aware
# pass had deliberately left alone, re-merging the two fields it had just
# separated. Removed - every shape this connector needs to recover from a
# wrap now has its own precise pattern instead.
_LINE_GAP = r"(?:[ \t]*\n[ \t\n]*)?"


def _loose(*tokens: str) -> "re.Pattern[str]":
    """Builds a shape pattern that also tolerates an optional line-break
    (never a bare space - see the module comment above) between any two of
    its positions, so a value split across wrapped PDF lines still matches
    as one field without also matching across an unrelated same-line gap.

    `\\b` at each end, same as every real detector pattern this mirrors -
    without it, e.g. the 7-digit NTN shape could match a 7-digit slice out
    of the *middle* of an unrelated longer digit run, which the tight
    detector regexes it mirrors would never do (a `\\b` position can't exist
    between two digits, only at a run's actual start/end)."""
    return re.compile(r"\b" + _LINE_GAP.join(tokens) + r"\b")


_CNIC_DASHED_LOOSE = _loose(*([r"\d"] * 5 + ["-"] + [r"\d"] * 7 + ["-"] + [r"\d"]))
_CNIC_BARE_LOOSE = _loose(*([r"\d"] * 13))
_NTN_WITH_SUFFIX_LOOSE = _loose(*([r"\d"] * 7 + ["-"] + [r"\d"]))
_NTN_BARE_LOOSE = _loose(*([r"\d"] * 7))
_PASSPORT_LOOSE = _loose(*(["[Pp]", "[Aa]"] + [r"\d"] * 7))
_IBAN_PK_LOOSE = _loose(*(["[Pp]", "[Kk]"] + [r"\d"] * 2 + [r"[A-Za-z]"] * 4 + [r"\d"] * 16))

# NTN's optional "-<digit>" check-digit suffix means a value can legally end
# either way - try the longer (with-suffix) shape first so a wrapped
# "1234567-8" isn't matched as just "1234567" with "-8" left behind.
_SHAPE_PATTERNS = (
    _CNIC_DASHED_LOOSE,
    _CNIC_BARE_LOOSE,
    _NTN_WITH_SUFFIX_LOOSE,
    _NTN_BARE_LOOSE,
    _PASSPORT_LOOSE,
    _IBAN_PK_LOOSE,
)


def _strip_whitespace(match: "re.Match[str]") -> str:
    return "".join(match.group().split())


def _rejoin_wrapped_digit_runs(text: str) -> str:
    for pattern in _SHAPE_PATTERNS:
        text = pattern.sub(_strip_whitespace, text)
    return text

# .xls (the legacy pre-2007 binary Excel format) and .doc (the legacy
# pre-2007 binary Word format) are deliberately not included - .xlsx/.docx
# have been the defaults for two decades, and the legacy formats would each
# need an entirely separate library (xlrd, and something like antiword/
# textract for .doc - the latter pulls in GPL-licensed tools in places) with
# its own license/maintenance status to verify, for formats that are now
# rare in practice.
#
# .jpg/.jpeg/.tiff/.bmp all go through the exact same _extract_image_text
# OCR path .png already used - no new dependency, since Pillow (already a
# dependency for .png) opens all of these natively, and pytesseract's OCR
# step doesn't care what format the image started as.
#
# .md needs no dedicated extractor - Markdown's syntax (#, **, [text](url),
# ...) is plain text, not a binary container the way .xlsx/.docx/.pdf are, so
# it falls through to the same UTF-8 decode .txt/.csv already use below.
#
# Same reasoning extends to every format below that's just structured plain
# text, not a binary container - .tsv (tab-delimited, same family as .csv),
# .json/.xml/.yaml/.yml (all text-serialized data formats), .sql (text DDL/
# DML), .log (plain text by definition). None of these need parsing to find
# sensitive values in them - the raw serialized text already contains
# whatever CNIC/IBAN/email/etc. value it holds, syntax characters and all,
# exactly the same way .md's Markdown syntax doesn't hide a value from a
# regex detector.
# .msg (Outlook's proprietary binary email format) is deliberately not
# included - the standard Python library for it (extract-msg) is GPL-2.0+,
# which Argus's Apache-2.0 licensing can't depend on. .eml (a single RFC 822
# message) and .mbox (a concatenation of them) need no such dependency at
# all - both parse via Python's own stdlib `email`/`mailbox` modules.
#
# .rtf (via striprtf, BSD-3-Clause) and .odt/.ods (via odfpy, dual-licensed
# and used here under its Apache-2.0 option - matching Argus's own license)
# were both license-checked before adding, same diligence as every other
# dependency in this file.
SUPPORTED_EXTENSIONS: FrozenSet[str] = frozenset(
    {
        ".txt",
        ".csv",
        ".md",
        ".tsv",
        ".json",
        ".xml",
        ".yaml",
        ".yml",
        ".sql",
        ".log",
        ".rtf",
        ".xlsx",
        ".docx",
        ".ods",
        ".odt",
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".tiff",
        ".bmp",
        ".eml",
        ".mbox",
    }
)


def _extract_xlsx_text(filename: str, content: bytes) -> str:
    """Every cell's value, across every sheet, tab-joined per row and
    newline-joined per row.

    Tab rather than space: engine/detectors/__init__.py's
    _synthesize_column_labeled_rows re-synthesizes "Header: value" pairs for
    label-anchored detectors (DOB, NAME_ADDRESS_COMBO, MRN, ...) whenever a
    sheet's header row and every data row split into the same number of cells
    on a tab or comma - a space-joined row can't be split back into cells at
    all (values routinely contain spaces themselves, e.g. "Ahmad Ali"), so
    that synthesis silently never fired for any .xlsx upload: DOB/Address/MRN
    were only ever found on real (unsynthesized) text where the label already
    happened to sit right next to its value, which a spreadsheet's row/column
    layout essentially never does. Real reported case: a "DOB"/"Address"
    column present in the file, zero DOB/NAME_ADDRESS_COMBO matches produced.
    Tab is never a legitimate character inside a cell's own value, so this
    doesn't lose any real content the space-joined form had.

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
                    lines.append("\t".join(cells))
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


def _extract_rtf_text(filename: str, content: bytes) -> str:
    """RTF's control words (\\b, \\par, ...) are themselves plain ASCII, so
    decoding as latin-1 (never fails - it's a 1:1 mapping over all 256 byte
    values, unlike utf-8) is enough to hand striprtf a string; any non-ASCII
    character is instead represented by RTF's own \\uNNNN escape, which
    striprtf resolves back to the real character regardless of this file's
    original byte encoding."""
    try:
        return rtf_to_text(content.decode("latin-1"))
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as an RTF document: {exc}") from exc


def _extract_odt_text(filename: str, content: bytes) -> str:
    """Every paragraph's text, plus every table cell's text - same shape as
    _extract_docx_text above, .odt's own tables included. odf.teletype's
    extractText walks an element's children for its text content, which is
    also what lets this recover text a paragraph splits across multiple
    runs (bold/italic spans, ...), not just a top-level text node.

    Unlike python-docx's `document.paragraphs` (top-level body paragraphs
    only), odfpy's getElementsByType(P) returns *every* <text:p> in the
    document regardless of nesting - including ones inside a table cell -
    confirmed empirically, not assumed. Extracting those again via the
    table-cell loop below would double every table cell's text in the
    output, doubling its match count too. The cell paragraphs are
    identified up front and excluded from the top-level paragraph pass so
    each one is only extracted once."""
    try:
        document = load_odf(io.BytesIO(content))
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as an OpenDocument text file: {exc}") from exc

    cells = document.getElementsByType(odf_table.TableCell)
    cell_paragraph_ids = {id(p) for cell in cells for p in cell.getElementsByType(odf_text.P)}

    lines = [
        odf_teletype.extractText(p) for p in document.getElementsByType(odf_text.P) if id(p) not in cell_paragraph_ids
    ]
    for row in document.getElementsByType(odf_table.TableRow):
        cell_texts = [odf_teletype.extractText(cell) for cell in row.getElementsByType(odf_table.TableCell)]
        cell_texts = [c for c in cell_texts if c]
        if cell_texts:
            lines.append(" ".join(cell_texts))
    return "\n".join(line for line in lines if line)


def _extract_ods_text(filename: str, content: bytes) -> str:
    """Every cell's text, tab-joined per row - same tab-not-space reasoning
    as _extract_xlsx_text above (lets _synthesize_column_labeled_rows
    re-derive "Header: value" pairs for label-anchored detectors)."""
    try:
        document = load_odf(io.BytesIO(content))
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as an OpenDocument spreadsheet: {exc}") from exc

    lines = []
    for row in document.getElementsByType(odf_table.TableRow):
        cells = [odf_teletype.extractText(cell) for cell in row.getElementsByType(odf_table.TableCell)]
        cells = [c for c in cells if c]
        if cells:
            lines.append("\t".join(cells))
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


def _extract_email_body_text(msg: Message) -> str:
    """Prefers every text/plain body part; a multipart message with no
    text/plain part at all falls back to its text/html part(s) with tags
    stripped by a crude regex (not real HTML parsing - good enough here,
    since leftover markup fragments don't stop a regex detector from
    matching a value inside them, this just keeps obvious tag noise out of
    the extracted text). Attachments (any other content type) are not
    walked into - scanning inside an email's attachments is the same kind of
    problem as scanning inside an archive, out of scope for this connector."""
    plain_parts = []
    html_parts = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        try:
            payload = part.get_content()
        except Exception:
            continue
        if not isinstance(payload, str):
            continue
        if part.get_content_type() == "text/plain":
            plain_parts.append(payload)
        elif part.get_content_type() == "text/html":
            html_parts.append(re.sub(r"<[^>]+>", " ", payload))

    return "\n".join(plain_parts) if plain_parts else "\n".join(html_parts)


def _extract_message_text(msg: Message) -> str:
    """Headers a sensitive value could plausibly appear in (notably From/To/
    Cc, exactly what EMAIL's own detector looks for) plus the body, via
    _extract_email_body_text. Shared by both _extract_eml_text (one message)
    and _extract_mbox_text (many) - an mbox is really just many .eml
    messages back to back."""
    lines = [f"{header}: {value}" for header in ("From", "To", "Cc", "Subject", "Date") if (value := msg.get(header))]
    lines.append(_extract_email_body_text(msg))
    return "\n".join(lines)


def _extract_eml_text(filename: str, content: bytes) -> str:
    """A single RFC 822 email, via the stdlib `email` module -
    `policy=email_policy.default` gives modern EmailMessage objects (whose
    `.get_content()` handles charset/quoted-printable/base64 decoding
    automatically) rather than the legacy compat32 `Message` API. Unlike
    every other extractor here, there's no realistic "unparseable" case to
    raise ValueError for: RFC 822 parsing is deliberately lenient (garbage
    input just becomes a message with empty/missing headers and everything
    else as body), so arbitrary bytes never actually throw here - the
    try/except below exists only as a backstop, not because it's expected
    to trigger in practice."""
    try:
        msg = email.message_from_bytes(content, policy=email_policy.default)
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as an email (.eml): {exc}") from exc
    return _extract_message_text(msg)


def _extract_mbox_text(filename: str, content: bytes) -> str:
    """A concatenation of RFC 822 emails. `mailbox.mbox` needs an actual file
    on disk (it manages its own file locking/reading, unlike every other
    extractor here which works purely off in-memory bytes) - the uploaded
    content is written to a throwaway temp file for exactly as long as
    parsing takes, then removed. `factory` gives each message the same
    modern EmailMessage type _extract_eml_text uses."""
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".mbox") as tmp:
            tmp.write(content)
            tmp_path = tmp.name
        box = mailbox.mbox(tmp_path, factory=lambda f: email.message_from_binary_file(f, policy=email_policy.default))
        try:
            lines = [_extract_message_text(msg) for msg in box]
        finally:
            box.close()
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as an mbox archive: {exc}") from exc
    finally:
        if tmp_path is not None:
            os.unlink(tmp_path)
    return "\n\n".join(lines)


def _extract_image_text(filename: str, content: bytes) -> str:
    """OCR via Tesseract, through the pytesseract wrapper. Requires the
    `tesseract` binary at runtime (installed via apt-get in
    deploy/api.Dockerfile, NOT a pip package - pytesseract only wraps the
    CLI, it isn't an OCR engine itself). Best-effort text recognition, not
    lossless extraction like every other connector here - accuracy depends
    on image resolution, contrast, and font/handwriting, so an image scan
    finding nothing is weaker evidence of "nothing sensitive here" than the
    same result from a text-layer format.

    Shared across every raster format this connector supports (.png/.jpg/
    .jpeg/.tiff/.bmp) - Pillow's Image.open already detects the real format
    from the file's own header bytes, not its extension, and pytesseract
    works identically once an image is open regardless of its original
    format, so there's nothing PNG-specific left in this function.
    """
    try:
        image = Image.open(io.BytesIO(content))
    except Exception as exc:
        raise ValueError(f"Could not read '{filename}' as an image: {exc}") from exc

    try:
        return pytesseract.image_to_string(image)
    except pytesseract.TesseractNotFoundError as exc:
        raise ValueError("Tesseract OCR is not installed on this server - image scanning is unavailable") from exc


_EXTRACTORS = {
    ".xlsx": _extract_xlsx_text,
    ".docx": _extract_docx_text,
    ".pdf": _extract_pdf_text,
    ".png": _extract_image_text,
    ".jpg": _extract_image_text,
    ".jpeg": _extract_image_text,
    ".tiff": _extract_image_text,
    ".bmp": _extract_image_text,
    ".eml": _extract_eml_text,
    ".mbox": _extract_mbox_text,
    ".rtf": _extract_rtf_text,
    ".odt": _extract_odt_text,
    ".ods": _extract_ods_text,
}


def extract_text(filename: str, content: bytes) -> str:
    """Decode an uploaded file's bytes to text for scanning.

    Plain-text formats (.txt/.csv/.md/.tsv/.json/.xml/.yaml/.yml/.sql/.log)
    are decoded directly; .xlsx/.docx/.pdf/.eml/.mbox/.rtf/.odt/.ods each
    have dedicated extraction, and .png/.jpg/.jpeg/.tiff/.bmp all share one
    OCR extractor (see the functions above). Other binary formats (legacy
    .doc/.xls, .msg) still aren't supported - see the SUPPORTED_EXTENSIONS
    comment for why.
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
