from typing import Any, Dict, List, Optional, Tuple

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from . import file as file_connector
from ..detectors import detect_all
from ..detectors.base import Match
from ..detectors.custom import CustomPatternDef

DEFAULT_MAX_OBJECT_BYTES = 20 * 1024 * 1024  # avoid pulling huge objects into memory synchronously
DEFAULT_MAX_OBJECTS = 500  # per prefix scan, before the caller has to page or narrow the prefix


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


def list_object_keys(
    bucket: str,
    prefix: str = "",
    *,
    max_objects: int = DEFAULT_MAX_OBJECTS,
    endpoint_url: Optional[str] = None,
    region_name: Optional[str] = None,
    client=None,
) -> Tuple[List[str], bool]:
    """List up to `max_objects` keys under `prefix` (empty prefix = whole bucket).

    Returns (keys, truncated) - `truncated` is True when the prefix has more objects
    than `max_objects` allowed us to collect, so the caller knows the result is partial.
    """
    client = client or build_client(endpoint_url, region_name)

    keys: List[str] = []
    continuation_token: Optional[str] = None
    truncated = False

    while len(keys) < max_objects:
        params: Dict[str, Any] = {
            "Bucket": bucket,
            "Prefix": prefix,
            "MaxKeys": min(1000, max_objects - len(keys)),
        }
        if continuation_token:
            params["ContinuationToken"] = continuation_token

        try:
            response = client.list_objects_v2(**params)
        except (BotoCoreError, ClientError) as exc:
            raise ValueError(f"Could not list s3://{bucket}/{prefix}: {exc}") from exc

        keys.extend(obj["Key"] for obj in response.get("Contents", []))

        if not response.get("IsTruncated"):
            break
        if len(keys) >= max_objects:
            truncated = True
            break
        continuation_token = response.get("NextContinuationToken")

    return keys[:max_objects], truncated


def scan_prefix(
    bucket: str,
    prefix: str = "",
    *,
    max_objects: int = DEFAULT_MAX_OBJECTS,
    endpoint_url: Optional[str] = None,
    region_name: Optional[str] = None,
    client=None,
    custom_patterns: Optional[List[CustomPatternDef]] = None,
) -> Dict[str, Any]:
    """Scan every object under a prefix. A per-object failure (unsupported type, too
    large, unreadable) is skipped rather than aborting the whole scan - a single stray
    .doc in an otherwise-scannable prefix shouldn't block everything else."""
    client = client or build_client(endpoint_url, region_name)

    keys, truncated = list_object_keys(
        bucket, prefix, max_objects=max_objects, endpoint_url=endpoint_url, region_name=region_name, client=client
    )

    matches: List[Match] = []
    scanned_keys: List[str] = []
    skipped: List[Dict[str, str]] = []

    for key in keys:
        try:
            text = fetch_object_text(bucket, key, endpoint_url=endpoint_url, region_name=region_name, client=client)
        except ValueError as exc:
            skipped.append({"key": key, "reason": str(exc)})
            continue

        scanned_keys.append(key)
        for match in detect_all(text, custom_patterns=custom_patterns):
            match.metadata = {**match.metadata, "key": key}
            matches.append(match)

    return {
        "matches": matches,
        "scanned_keys": scanned_keys,
        "skipped": skipped,
        "truncated": truncated,
    }
