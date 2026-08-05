import pytest

from engine.connectors import file as file_connector


def test_extracts_txt_content():
    text = file_connector.extract_text("notes.txt", b"CNIC: 42101-1234567-1")
    assert text == "CNIC: 42101-1234567-1"


def test_extracts_csv_content():
    text = file_connector.extract_text("customers.csv", b"name,cnic\nAli,42101-1234567-1\n")
    assert "42101-1234567-1" in text


def test_unsupported_extension_raises():
    with pytest.raises(ValueError, match="Unsupported file type"):
        file_connector.extract_text("report.pdf", b"%PDF-1.4 ...")


def test_no_extension_raises():
    with pytest.raises(ValueError, match="Unsupported file type"):
        file_connector.extract_text("README", b"hello")


def test_invalid_utf8_raises():
    with pytest.raises(ValueError, match="Could not decode"):
        file_connector.extract_text("bad.txt", b"\xff\xfe\x00\x01")
