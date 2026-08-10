import io

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber

from engine.connectors import s3 as s3_connector


def _stubbed_client():
    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    return client, Stubber(client)


def _body_response(content: bytes) -> dict:
    return {"Body": StreamingBody(io.BytesIO(content), len(content)), "ContentLength": len(content)}


def test_fetch_object_text_scans_txt_content():
    client, stubber = _stubbed_client()
    body = b"My CNIC is 42101-1234567-1."
    stubber.add_response("head_object", {"ContentLength": len(body)}, {"Bucket": "docs", "Key": "notes.txt"})
    stubber.add_response("get_object", _body_response(body), {"Bucket": "docs", "Key": "notes.txt"})

    with stubber:
        text = s3_connector.fetch_object_text("docs", "notes.txt", client=client)

    assert text == body.decode("utf-8")


def test_object_too_large_raises_before_downloading():
    client, stubber = _stubbed_client()
    stubber.add_response("head_object", {"ContentLength": 999}, {"Bucket": "docs", "Key": "big.txt"})
    # No get_object stubbed -> the test fails if the code tries to download anyway.

    with stubber:
        with pytest.raises(ValueError, match="exceeds"):
            s3_connector.fetch_object_text("docs", "big.txt", client=client, max_bytes=100)


def test_missing_object_raises_value_error():
    client, stubber = _stubbed_client()
    stubber.add_client_error(
        "head_object",
        service_error_code="404",
        service_message="Not Found",
        http_status_code=404,
    )

    with stubber:
        with pytest.raises(ValueError, match="Could not access"):
            s3_connector.fetch_object_text("docs", "missing.txt", client=client)


def test_unsupported_extension_raises():
    # .doc (legacy pre-2007 Word) is deliberately not supported - see the
    # SUPPORTED_EXTENSIONS comment in engine/connectors/file.py for why.
    client, stubber = _stubbed_client()
    body = b"legacy word doc bytes"
    stubber.add_response("head_object", {"ContentLength": len(body)}, {"Bucket": "docs", "Key": "report.doc"})
    stubber.add_response("get_object", _body_response(body), {"Bucket": "docs", "Key": "report.doc"})

    with stubber:
        with pytest.raises(ValueError, match="Unsupported file type"):
            s3_connector.fetch_object_text("docs", "report.doc", client=client)


def test_list_object_keys_paginates_across_pages():
    client, stubber = _stubbed_client()
    stubber.add_response(
        "list_objects_v2",
        {"Contents": [{"Key": "a.txt"}, {"Key": "b.txt"}], "IsTruncated": True, "NextContinuationToken": "tok"},
        {"Bucket": "docs", "Prefix": "customers/", "MaxKeys": 500},
    )
    stubber.add_response(
        "list_objects_v2",
        {"Contents": [{"Key": "c.txt"}], "IsTruncated": False},
        {"Bucket": "docs", "Prefix": "customers/", "MaxKeys": 498, "ContinuationToken": "tok"},
    )

    with stubber:
        keys, truncated = s3_connector.list_object_keys("docs", "customers/", max_objects=500, client=client)

    assert keys == ["a.txt", "b.txt", "c.txt"]
    assert truncated is False


def test_list_object_keys_reports_truncated_when_cap_reached():
    client, stubber = _stubbed_client()
    stubber.add_response(
        "list_objects_v2",
        {"Contents": [{"Key": "a.txt"}, {"Key": "b.txt"}], "IsTruncated": True, "NextContinuationToken": "tok"},
        {"Bucket": "docs", "Prefix": "", "MaxKeys": 2},
    )

    with stubber:
        keys, truncated = s3_connector.list_object_keys("docs", "", max_objects=2, client=client)

    assert keys == ["a.txt", "b.txt"]
    assert truncated is True


def test_list_object_keys_empty_prefix_lists_whole_bucket():
    client, stubber = _stubbed_client()
    stubber.add_response(
        "list_objects_v2",
        {"Contents": [{"Key": "a.txt"}], "IsTruncated": False},
        {"Bucket": "docs", "Prefix": "", "MaxKeys": 500},
    )

    with stubber:
        keys, truncated = s3_connector.list_object_keys("docs", client=client)

    assert keys == ["a.txt"]
    assert truncated is False


def test_scan_prefix_skips_unsupported_objects_and_scans_rest():
    client, stubber = _stubbed_client()
    stubber.add_response(
        "list_objects_v2",
        {"Contents": [{"Key": "notes.txt"}, {"Key": "report.doc"}], "IsTruncated": False},
        {"Bucket": "docs", "Prefix": "", "MaxKeys": 500},
    )
    txt_body = b"My CNIC is 42101-1234567-1."
    stubber.add_response("head_object", {"ContentLength": len(txt_body)}, {"Bucket": "docs", "Key": "notes.txt"})
    stubber.add_response("get_object", _body_response(txt_body), {"Bucket": "docs", "Key": "notes.txt"})
    doc_body = b"legacy word doc bytes"
    stubber.add_response("head_object", {"ContentLength": len(doc_body)}, {"Bucket": "docs", "Key": "report.doc"})
    stubber.add_response("get_object", _body_response(doc_body), {"Bucket": "docs", "Key": "report.doc"})

    with stubber:
        result = s3_connector.scan_prefix("docs", "", client=client)

    assert result["scanned_keys"] == ["notes.txt"]
    assert len(result["skipped"]) == 1
    assert result["skipped"][0]["key"] == "report.doc"
    assert "Unsupported file type" in result["skipped"][0]["reason"]
    assert result["truncated"] is False

    cnic_matches = [m for m in result["matches"] if m.detector == "CNIC"]
    assert len(cnic_matches) == 1
    assert cnic_matches[0].metadata["key"] == "notes.txt"
