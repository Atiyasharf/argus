import io
import shutil

import docx
import openpyxl
import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas

from engine.connectors import file as file_connector
from engine.detectors import detect_all

# OCR tests need the actual `tesseract` binary on PATH (pytesseract only
# wraps the CLI, see engine/connectors/file.py) - present in the real
# container (deploy/api.Dockerfile installs it via apt-get) but not
# guaranteed on every dev machine, so these skip cleanly rather than fail
# where it's genuinely absent, same pattern as api/tests' requires_db.
requires_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract binary not on PATH")


def _build_xlsx(sheets: dict) -> bytes:
    """Builds real .xlsx bytes in memory - sheets is {sheet_name: [[row, of, cells], ...]}."""
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)  # default blank sheet, not part of the fixture
    for name, rows in sheets.items():
        ws = workbook.create_sheet(name)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


def _build_docx(paragraphs=(), table_rows=None) -> bytes:
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    if table_rows:
        table = document.add_table(rows=0, cols=len(table_rows[0]))
        for row_values in table_rows:
            row = table.add_row()
            for cell, value in zip(row.cells, row_values):
                cell.text = value
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def _build_odt(paragraphs=(), table_rows=None) -> bytes:
    from odf.opendocument import OpenDocumentText
    from odf.table import Table, TableCell, TableRow
    from odf.text import P

    document = OpenDocumentText()
    for text in paragraphs:
        document.text.addElement(P(text=text))
    if table_rows:
        table = Table()
        for row_values in table_rows:
            row = TableRow()
            for value in row_values:
                cell = TableCell()
                cell.addElement(P(text=value))
                row.addElement(cell)
            table.addElement(row)
        document.text.addElement(table)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def _build_ods(sheets: dict) -> bytes:
    """sheets is {sheet_name: [[row, of, cells], ...]}."""
    from odf.opendocument import OpenDocumentSpreadsheet
    from odf.table import Table, TableCell, TableRow
    from odf.text import P

    document = OpenDocumentSpreadsheet()
    for name, rows in sheets.items():
        table = Table(name=name)
        for row_values in rows:
            row = TableRow()
            for value in row_values:
                cell = TableCell()
                cell.addElement(P(text=value))
                row.addElement(cell)
            table.addElement(row)
        document.spreadsheet.addElement(table)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def _build_pdf(lines: list) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(400, 200))
    y = 170
    for line in lines:
        c.drawString(20, y, line)
        y -= 20
    c.save()
    return buf.getvalue()


def _build_image_with_text(text: str, image_format: str = "PNG") -> bytes:
    img = Image.new("RGB", (900, 150), color="white")
    draw = ImageDraw.Draw(img)
    # Pillow's built-in scalable default font - no external TTF file needed,
    # so this renders identically in the Docker container (no bundled
    # fonts) as it does on any dev machine.
    font = ImageFont.load_default(size=36)
    draw.text((20, 40), text, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, format=image_format)
    return buf.getvalue()


def _build_png_with_text(text: str) -> bytes:
    return _build_image_with_text(text, "PNG")


def test_extracts_txt_content():
    text = file_connector.extract_text("notes.txt", b"CNIC: 42101-1234567-1")
    assert text == "CNIC: 42101-1234567-1"


def test_extracts_csv_content():
    text = file_connector.extract_text("customers.csv", b"name,cnic\nAli,42101-1234567-1\n")
    assert "42101-1234567-1" in text


def test_extracts_md_content():
    # No dedicated parser needed - Markdown syntax is plain text, so this
    # decodes the same way .txt/.csv do, formatting characters and all.
    text = file_connector.extract_text("notes.md", b"# Customer\n\n- CNIC: **42101-1234567-1**\n")
    assert "42101-1234567-1" in text


@pytest.mark.parametrize(
    "filename,content",
    [
        ("customers.tsv", b"name\tcnic\nAli\t42101-1234567-1\n"),
        ("customers.json", b'{"name": "Ali", "cnic": "42101-1234567-1"}'),
        ("customers.xml", b"<customer><cnic>42101-1234567-1</cnic></customer>"),
        ("customers.yaml", b"name: Ali\ncnic: 42101-1234567-1\n"),
        ("customers.yml", b"name: Ali\ncnic: 42101-1234567-1\n"),
        ("seed.sql", b"INSERT INTO customers (cnic) VALUES ('42101-1234567-1');"),
        ("app.log", b"2026-08-31 12:00:00 INFO customer cnic=42101-1234567-1\n"),
    ],
)
def test_extracts_other_plaintext_formats(filename, content):
    # Same no-dedicated-parser reasoning as .md above - each of these is
    # structured plain text, not a binary container, so the value is found
    # in the raw decoded text exactly as stored.
    text = file_connector.extract_text(filename, content)
    assert "42101-1234567-1" in text


def test_extracts_eml_headers_and_body():
    raw = (
        b"From: sender@example.com\r\n"
        b"To: receiver@example.com\r\n"
        b"Subject: Customer info\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"\r\n"
        b"Customer CNIC is 42101-1234567-1.\r\n"
    )
    text = file_connector.extract_text("message.eml", raw)
    assert "42101-1234567-1" in text
    assert "sender@example.com" in text


def test_extracts_eml_multipart_prefers_plain_over_html():
    raw = (
        b"From: a@example.com\r\n"
        b'Content-Type: multipart/alternative; boundary="BOUND"\r\n'
        b"\r\n"
        b"--BOUND\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"\r\n"
        b"Customer CNIC is 42101-1234567-1.\r\n"
        b"--BOUND\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n"
        b"\r\n"
        b"<p>Customer CNIC is 99999-9999999-9.</p>\r\n"
        b"--BOUND--\r\n"
    )
    text = file_connector.extract_text("message.eml", raw)
    assert "42101-1234567-1" in text
    assert "99999-9999999-9" not in text


def test_extracts_eml_falls_back_to_html_when_no_plain_part():
    raw = (
        b"From: a@example.com\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n"
        b"\r\n"
        b"<p>Customer CNIC is 42101-1234567-1.</p>\r\n"
    )
    text = file_connector.extract_text("message.eml", raw)
    assert "42101-1234567-1" in text


def test_eml_on_arbitrary_bytes_does_not_raise():
    # RFC 822 parsing is deliberately lenient - unlike every other format
    # here, there's no realistic "corrupt file" case that raises: garbage
    # input just becomes a message with no real headers and everything else
    # folded into the body.
    file_connector.extract_text("message.eml", b"\xff\xfe\x00\x01" * 10)


def test_extracts_mbox_multiple_messages():
    raw = (
        b"From MAILER-DAEMON Fri Jan  1 00:00:00 2026\r\n"
        b"From: a@example.com\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"\r\n"
        b"Customer CNIC is 42101-1234567-1.\r\n"
        b"\r\n"
        b"From MAILER-DAEMON Fri Jan  1 00:01:00 2026\r\n"
        b"From: b@example.com\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"\r\n"
        b"Nothing sensitive here.\r\n"
    )
    text = file_connector.extract_text("archive.mbox", raw)
    assert "42101-1234567-1" in text
    assert "a@example.com" in text
    assert "Nothing sensitive here." in text


def test_unsupported_extension_raises():
    # .doc (legacy pre-2007 Word) is deliberately not supported - see the
    # SUPPORTED_EXTENSIONS comment in engine/connectors/file.py for why.
    with pytest.raises(ValueError, match="Unsupported file type"):
        file_connector.extract_text("report.doc", b"legacy word doc bytes")


def test_no_extension_raises():
    with pytest.raises(ValueError, match="Unsupported file type"):
        file_connector.extract_text("README", b"hello")


def test_invalid_utf8_raises():
    with pytest.raises(ValueError, match="Could not decode"):
        file_connector.extract_text("bad.txt", b"\xff\xfe\x00\x01")


def test_extracts_xlsx_content_across_sheets():
    content = _build_xlsx(
        {
            "Customers": [["name", "cnic"], ["Ali", "42101-1234567-1"]],
            "Notes": [["free text"], ["nothing sensitive here"]],
        }
    )
    text = file_connector.extract_text("customers.xlsx", content)
    assert "42101-1234567-1" in text
    assert "nothing sensitive here" in text


def test_xlsx_skips_none_cells_without_crashing():
    # A row with gaps (some cells never written) shouldn't produce "None" in
    # the extracted text or blow up the join.
    content = _build_xlsx({"Sheet1": [["a", None, "42101-1234567-1"]]})
    text = file_connector.extract_text("sparse.xlsx", content)
    assert "None" not in text
    assert "42101-1234567-1" in text


def test_xlsx_numeric_and_empty_cells():
    content = _build_xlsx({"Sheet1": [["id", "amount"], [1, 42101.5], [2, None]]})
    text = file_connector.extract_text("numbers.xlsx", content)
    assert "42101.5" in text


def test_corrupt_xlsx_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        file_connector.extract_text("broken.xlsx", b"this is not a real xlsx file")


def test_xlsx_extension_is_advertised_in_unsupported_error():
    with pytest.raises(ValueError, match=r"\.xlsx"):
        file_connector.extract_text("report.doc", b"legacy word doc bytes")


def test_xlsx_rows_are_tab_joined_not_space_joined():
    # Real reported bug: a space-joined row can't be split back into cells at
    # all (values routinely contain spaces themselves, e.g. "Ahmad Ali"), so
    # engine/detectors/__init__.py's column-header synthesis - which needs a
    # tab or comma delimiter - silently never fired for any .xlsx upload.
    content = _build_xlsx({"Sheet1": [["Full Name", "CNIC"], ["Ahmad Ali", "42101-1234567-1"]]})
    text = file_connector.extract_text("customers.xlsx", content)
    assert "Full Name\tCNIC" in text
    assert "Ahmad Ali\t42101-1234567-1" in text


def test_xlsx_dob_and_address_are_detected_via_column_headers():
    # End-to-end: a DOB/Address column, positioned far from its own header in
    # the flattened text the way a real spreadsheet always is, must still be
    # found - this was the exact shape of data a user reported as silently
    # producing zero DOB/NAME_ADDRESS_COMBO matches.
    content = _build_xlsx(
        {
            "Sheet1": [
                ["Full Name", "Mobile", "CNIC", "Date of Birth", "Address"],
                ["Ahmad Ali", "0300-1234567", "42101-1234567-1", "1990-05-15", "House 1, Lahore"],
            ]
        }
    )
    text = file_connector.extract_text("customers.xlsx", content)
    matches = detect_all(text)
    detectors = {m.detector for m in matches}
    assert "DOB" in detectors
    assert "NAME_ADDRESS_COMBO" in detectors
    assert "CNIC" in detectors
    assert "MOBILE_PK" in detectors


# ---------------------------------------------------------------- .docx


def test_extracts_docx_paragraph_text():
    content = _build_docx(paragraphs=["My CNIC is 42101-1234567-1.", "Nothing else sensitive here."])
    text = file_connector.extract_text("notes.docx", content)
    assert "42101-1234567-1" in text
    assert "Nothing else sensitive here." in text


def test_extracts_docx_table_cell_text():
    content = _build_docx(
        paragraphs=["Customer record:"],
        table_rows=[["name", "cnic"], ["Ali Raza", "42101-1234567-1"]],
    )
    text = file_connector.extract_text("customers.docx", content)
    assert "42101-1234567-1" in text
    assert "Customer record:" in text


def test_corrupt_docx_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        file_connector.extract_text("broken.docx", b"this is not a real docx file")


# ---------------------------------------------------------------- .rtf


def test_extracts_rtf_content():
    raw = rb"{\rtf1\ansi\deff0 {\b Customer CNIC is} 42101-1234567-1.\par}"
    text = file_connector.extract_text("notes.rtf", raw)
    assert "42101-1234567-1" in text
    # Control words themselves must not survive into the extracted text.
    assert "\\rtf1" not in text and "\\b" not in text


# ---------------------------------------------------------------- .odt


def test_extracts_odt_paragraph_text():
    content = _build_odt(paragraphs=["Customer CNIC is 42101-1234567-1."])
    text = file_connector.extract_text("notes.odt", content)
    assert "42101-1234567-1" in text


def test_extracts_odt_table_cell_text_without_duplication():
    content = _build_odt(
        paragraphs=["Customer record:"],
        table_rows=[["name", "cnic"], ["Ali Raza", "42101-1234567-1"]],
    )
    text = file_connector.extract_text("customers.odt", content)
    assert "Customer record:" in text
    # Exactly once - a real bug caught in testing: odfpy's getElementsByType(P)
    # returns table-cell paragraphs too, so a naive top-level-paragraph loop
    # plus a separate table loop double-counts every cell's text.
    assert text.count("42101-1234567-1") == 1


def test_corrupt_odt_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        file_connector.extract_text("broken.odt", b"this is not a real odt file")


# ---------------------------------------------------------------- .ods


def test_extracts_ods_content_across_sheets():
    content = _build_ods(
        {
            "Customers": [["name", "cnic"], ["Ali Raza", "42101-1234567-1"]],
            "Other": [["nothing", "sensitive"]],
        }
    )
    text = file_connector.extract_text("customers.ods", content)
    assert "42101-1234567-1" in text
    assert "nothing" in text


def test_corrupt_ods_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        file_connector.extract_text("broken.ods", b"this is not a real ods file")


# ---------------------------------------------------------------- .pdf


def test_extracts_pdf_text():
    content = _build_pdf(["My CNIC is 42101-1234567-1.", "Mobile: 0300-1234567"])
    text = file_connector.extract_text("notes.pdf", content)
    assert "42101-1234567-1" in text
    assert "0300-1234567" in text


def test_corrupt_pdf_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        file_connector.extract_text("broken.pdf", b"this is not a real pdf file")


def test_scanned_pdf_with_no_text_layer_yields_empty_text():
    # A single blank page has no embedded text layer at all - pypdf reads
    # it successfully but extracts nothing, same as a real scanned-image
    # PDF would. This is the documented limitation, not a crash.
    buf = io.BytesIO()
    canvas.Canvas(buf, pagesize=(400, 200)).save()
    text = file_connector.extract_text("blank.pdf", buf.getvalue())
    assert text == ""


# ------------------------------------------- .pdf: narrow-column wrapping
#
# Reported bug: a real PDF with narrow table columns wraps long values
# (CNIC, NTN, IBAN, Passport, mobile numbers) across multiple visual lines
# *within a single cell*. Every detector's regex breaks on the embedded
# newline this produces - except NTN's bare-7-digit pattern, which can
# still coincidentally match a surviving fragment of some *other* broken
# field (e.g. an IBAN's last 7 digits, isolated on their own line). The
# tool then looks like it found nothing but low-confidence NTNs, when the
# real problem is that everything else was silently lost to wrapping.
#
# Fixed via shape-aware reconstruction (see the module comment in
# engine/connectors/file.py above _SHAPE_PATTERNS): each of CNIC/NTN/
# PASSPORT/IBAN_PK has its own line-break-tolerant pattern mirroring its
# real detector shape, so a wrapped fragment is rejoined without ever
# reaching into a neighboring field's characters.


def test_pdf_recovers_a_field_wrapped_across_three_lines():
    # A CNIC ("42101-1234567-1") broken exactly the way a narrow column
    # wraps it: mid-way through each digit group, one fragment per line.
    content = _build_pdf(["Record: 42101-", "1234567", "-1", "no other fields here"])
    text = file_connector.extract_text("wrapped.pdf", content)
    matches = detect_all(text)
    cnic_matches = [m for m in matches if m.detector == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0].confidence.value in ("medium", "high")


def test_pdf_recovers_wrapped_iban_and_passport_next_to_each_other():
    # IBAN and Passport are both wrapped, back-to-back, same as the
    # reported bug's table layout - and both recover correctly since each
    # has its own shape pattern that stops at its own known length.
    content = _build_pdf(
        [
            "PK11TEST100000000",
            "0000001",
            "PA0000",
            "001",
        ]
    )
    text = file_connector.extract_text("wrapped2.pdf", content)
    matches = detect_all(text)
    types_found = {m.detector for m in matches}
    assert "IBAN_PK" in types_found
    assert "PASSPORT" in types_found


def test_pdf_recovers_adjacent_wrapped_cnic_and_ntn_with_no_separator():
    # Previously a known, documented limitation: a wrapped CNIC immediately
    # followed by a wrapped NTN, nothing letter-like between them, used to
    # get joined into one unmatched blob because the old heuristic couldn't
    # tell "wrap point inside one field" from "real boundary between two
    # fields" - both looked like a digit/dash on both sides of a newline.
    # Fixed by shape-aware reconstruction: CNIC's pattern stops at exactly
    # 15 characters (5+1+7+1+1), so it can never wander into the NTN that
    # follows, and the NTN pattern then finds its own fragment independently.
    content = _build_pdf(["30001-", "1000001-2", "1000001-1"])  # CNIC then NTN, no separator
    text = file_connector.extract_text("adjacent.pdf", content)
    matches = detect_all(text)
    cnic_matches = [m for m in matches if m.detector == "CNIC"]
    ntn_matches = [m for m in matches if m.detector == "NTN"]
    assert cnic_matches and cnic_matches[0].text == "30001-1000001-2"
    assert any(m.text == "1000001-1" for m in ntn_matches)


def test_pdf_recovers_cnic_wrapped_right_after_a_digit_ending_name():
    # Real reported case: a wide table row wraps across multiple lines, and
    # the name column ("Test User 1") happens to end in a digit right before
    # the CNIC column starts on the next line - so the line break sits
    # between two digits without either side actually being part of the
    # CNIC. The shape pattern's `\b` anchor means it only starts matching at
    # the CNIC's own first digit, not one digit early, so the leading digit
    # from the name is correctly left alone.
    content = _build_pdf(
        [
            "ID Name CNIC NTN Passport",
            "1 Test User 1",
            "30001-1000001-2 1000001-1 PA0000001",
        ]
    )
    text = file_connector.extract_text("row_wrap.pdf", content)
    matches = detect_all(text)
    cnic_matches = [m for m in matches if m.detector == "CNIC"]
    assert cnic_matches and cnic_matches[0].text == "30001-1000001-2"


def test_pdf_does_not_join_across_unrelated_prose():
    # The shape patterns only match CNIC/NTN/PASSPORT/IBAN_PK's own exact
    # digit/letter/dash shapes - ordinary sentences never match any of them,
    # wrapped or not, so they're left completely alone.
    content = _build_pdf(["This is a normal sentence", "that happens to span two lines."])
    text = file_connector.extract_text("prose.pdf", content)
    assert "This is a normal sentence" in text
    assert "that happens to span two lines." in text


def test_pdf_does_not_merge_adjacent_columns_on_one_unwrapped_line():
    # Regression: an earlier version of the rejoin heuristic matched *any*
    # whitespace, not just a line break, between two digit/dash characters.
    # That silently corrupted an ordinary, never-wrapped table row where a
    # CNIC column is immediately followed by an NTN column on the *same*
    # visual line, separated only by a single space (real reported case) -
    # the space got eaten the same way a genuine wrap point would, deleting
    # the CNIC match entirely and mangling the NTN one. Anchoring the
    # heuristic on an actual newline (not a bare space) fixes this: nothing
    # here ever wrapped, so nothing should be touched.
    content = _build_pdf(
        [
            "1 Test User 30001-1000001-2 1000001-1 PA0000001",
            "PK11TEST1000000000000001 +92 311 1000001",
        ]
    )
    text = file_connector.extract_text("row.pdf", content)
    matches = detect_all(text)
    types_found = {m.detector for m in matches}
    # Not exact-set equality: CREDIT_CARD's pattern is deliberately generic
    # (any 13-19 digit run) and can legitimately also match a CNIC's digits
    # coincidentally - detect_all shows both rather than picking one when
    # they're equally confident about the identical span (see
    # engine/detectors/__init__.py::_is_outclassed's docstring). What this
    # test actually guards is that every field this connector is responsible
    # for recovering is still present, not that nothing else ever matches.
    assert {"CNIC", "NTN", "PASSPORT", "IBAN_PK", "MOBILE_PK"}.issubset(types_found)
    cnic_matches = [m for m in matches if m.detector == "CNIC"]
    assert cnic_matches[0].text == "30001-1000001-2"


# ---------------------------------------------------------------- .png


@requires_tesseract
def test_extracts_png_text_via_ocr():
    content = _build_png_with_text("CNIC 42101-1234567-1")
    text = file_connector.extract_text("scan.png", content)
    assert "42101-1234567-1" in text


@requires_tesseract
def test_png_ocr_feeds_into_real_detection():
    # End-to-end: OCR output actually matches the CNIC detector, not just a
    # string-contains check against the raw OCR text.
    content = _build_png_with_text("CNIC 42101-1234567-1")
    text = file_connector.extract_text("scan.png", content)
    matches = detect_all(text)
    cnic_matches = [m for m in matches if m.detector == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0].confidence.value == "high"


def test_corrupt_png_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        file_connector.extract_text("broken.png", b"this is not a real png file")


# ------------------------------------------------ .jpg/.jpeg/.tiff/.bmp


@requires_tesseract
@pytest.mark.parametrize(
    "filename,image_format",
    [
        ("scan.jpg", "JPEG"),
        ("scan.jpeg", "JPEG"),
        ("scan.tiff", "TIFF"),
        ("scan.bmp", "BMP"),
    ],
)
def test_extracts_text_via_ocr_from_other_image_formats(filename, image_format):
    # Same OCR path .png already uses (_extract_image_text) - Pillow opens
    # each of these natively, no format-specific code needed.
    content = _build_image_with_text("CNIC 42101-1234567-1", image_format)
    text = file_connector.extract_text(filename, content)
    assert "42101-1234567-1" in text


def test_corrupt_jpg_raises_value_error():
    with pytest.raises(ValueError, match="Could not read"):
        file_connector.extract_text("broken.jpg", b"this is not a real jpg file")
