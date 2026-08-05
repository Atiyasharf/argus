from typing import Optional

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from . import file as file_connector

DEFAULT_MAX_OBJECT_BYTES = 20 * 1024 * 1024  # avoid pulling huge objects into memory synchronously


def build_client(endpoint_url: Optional[str] = None, region_name: Optional[str] = None):
    """Credentials are never accepted from callers - boto3's own chain (env vars, ~/.aws/credentials,
    or an instance role) supplies them server-side. `endpoint_url` lets this point at any
    S3-compatible store (MinIO, DigitalOcean Spaces, ...), not just AWS."""
    return boto3.client("s3", endpoint_url=endpoint_url, region_name=region_name)


def fetch_object_text(
    bucket: str,
    key: str,
    *,
    endpoint_url: Optional[str] = None,
    region_name: Optional[str] = None,
    max_bytes: int = DEFAULT_MAX_OBJECT_BYTES,
    client=None,
) -> str:
    """Fetch one object and decode it for scanning. `client` is an injection point for tests."""
    client = client or build_client(endpoint_url, region_name)

    try:
        head = client.head_object(Bucket=bucket, Key=key)
    except (BotoCoreError, ClientError) as exc:
        raise ValueError(f"Could not access s3://{bucket}/{key}: {exc}") from exc

    size = head.get("ContentLength", 0)
    if size > max_bytes:
        raise ValueError(f"Object s3://{bucket}/{key} is {size} bytes, exceeds the {max_bytes}-byte scan limit")

    try:
        obj = client.get_object(Bucket=bucket, Key=key)
        content = obj["Body"].read()
    except (BotoCoreError, ClientError) as exc:
        raise ValueError(f"Could not read s3://{bucket}/{key}: {exc}") from exc

    return file_connector.extract_text(key, content)
