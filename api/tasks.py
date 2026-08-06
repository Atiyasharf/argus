import asyncio
import base64
from typing import Any, Dict, List, Optional, Sequence, Tuple

import asyncpg
from celery import Celery

from api import history
from api.config import REDIS_URL, S3_ENDPOINT_URL, S3_REGION_NAME
from engine.connectors import db as db_connector
from engine.connectors import file as file_connector
from engine.connectors import s3 as s3_connector
from engine.detectors import detect_all
from engine.detectors.base import Match
from engine.policy import Tier, classify_matches, overall_tier

celery_app = Celery("argus", broker=REDIS_URL, backend=REDIS_URL)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    result_expires=60 * 60 * 24,  # Redis is the result store for this pass, not a durable audit log
)


def _classify(matches: Sequence[Match], policy: str = "default") -> Tuple[List[Tier], Tier]:
    tiers = classify_matches(matches, policy=policy)
    return tiers, overall_tier(tiers)


def _match_dicts(matches: Sequence[Match], tiers: Sequence[Tier]) -> List[Dict[str, Any]]:
    return [
        {
            "type": match.detector,
            "text": match.text,
            "start": match.start,
            "end": match.end,
            "confidence": match.confidence.value,
            "sensitivity": tier.value,
        }
        for match, tier in zip(matches, tiers)
    ]


@celery_app.task(name="argus.scan_file", bind=True)
def scan_file_task(self, filename: str, content_b64: str, policy: str = "default") -> Dict[str, Any]:
    scan_id = self.request.id
    content = base64.b64decode(content_b64)
    try:
        text = file_connector.extract_text(filename, content)
    except ValueError as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    matches = detect_all(text)
    tiers, overall = _classify(matches, policy)
    match_dicts = _match_dicts(matches, tiers)
    asyncio.run(
        history.record_scan(
            scan_id, "file", "async", policy, overall.value, match_dicts, source={"filename": filename}
        )
    )
    return {
        "scan_id": scan_id,
        "filename": filename,
        "policy": policy,
        "classification": overall.value,
        "matches": match_dicts,
    }


@celery_app.task(name="argus.scan_db", bind=True)
def scan_db_task(
    self, dsn: str, table: str, columns: Optional[List[str]], limit: int, policy: str = "default"
) -> Dict[str, Any]:
    scan_id = self.request.id
    try:
        db_connector.validate_identifier(table)
        for column in columns or []:
            db_connector.validate_identifier(column)
    except ValueError as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    async def _run() -> Dict[str, Any]:
        try:
            conn = await asyncpg.connect(dsn)
        except Exception:
            # Same reasoning as the sync endpoint: don't forward driver internals,
            # the DSN carries credentials.
            return {"scan_id": scan_id, "error": "Could not connect to the database with the given DSN."}

        try:
            matches, rows_scanned, result_columns = await db_connector.scan_table(conn, table, columns, limit)
        except Exception as exc:
            return {"scan_id": scan_id, "error": f"Scan failed: {exc}"}
        finally:
            await conn.close()

        tiers, overall = _classify(matches, policy)
        match_dicts = _match_dicts(matches, tiers)
        await history.record_scan(
            scan_id,
            "db",
            "async",
            policy,
            overall.value,
            match_dicts,
            source={"table": table, "columns": result_columns, "rows_scanned": rows_scanned},
        )
        return {
            "scan_id": scan_id,
            "table": table,
            "columns": result_columns,
            "rows_scanned": rows_scanned,
            "policy": policy,
            "classification": overall.value,
            "matches": match_dicts,
        }

    return asyncio.run(_run())


@celery_app.task(name="argus.scan_s3", bind=True)
def scan_s3_task(self, bucket: str, key: str, policy: str = "default") -> Dict[str, Any]:
    scan_id = self.request.id
    try:
        text = s3_connector.fetch_object_text(bucket, key, endpoint_url=S3_ENDPOINT_URL, region_name=S3_REGION_NAME)
    except ValueError as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    matches = detect_all(text)
    tiers, overall = _classify(matches, policy)
    match_dicts = _match_dicts(matches, tiers)
    asyncio.run(
        history.record_scan(
            scan_id, "s3", "async", policy, overall.value, match_dicts, source={"bucket": bucket, "key": key}
        )
    )
    return {
        "scan_id": scan_id,
        "bucket": bucket,
        "key": key,
        "policy": policy,
        "classification": overall.value,
        "matches": match_dicts,
    }


@celery_app.task(name="argus.scan_s3_prefix", bind=True)
def scan_s3_prefix_task(
    self, bucket: str, prefix: str, max_objects: int, policy: str = "default"
) -> Dict[str, Any]:
    scan_id = self.request.id
    try:
        result = s3_connector.scan_prefix(
            bucket, prefix, max_objects=max_objects, endpoint_url=S3_ENDPOINT_URL, region_name=S3_REGION_NAME
        )
    except ValueError as exc:
        return {"scan_id": scan_id, "error": str(exc)}

    matches = result["matches"]
    tiers, overall = _classify(matches, policy)
    match_dicts = [
        {
            "type": match.detector,
            "text": match.text,
            "start": match.start,
            "end": match.end,
            "confidence": match.confidence.value,
            "sensitivity": tier.value,
            "key": match.metadata["key"],
        }
        for match, tier in zip(matches, tiers)
    ]
    asyncio.run(
        history.record_scan(
            scan_id,
            "s3_prefix",
            "async",
            policy,
            overall.value,
            match_dicts,
            source={
                "bucket": bucket,
                "prefix": prefix,
                "scanned_keys": result["scanned_keys"],
                "skipped": result["skipped"],
                "truncated": result["truncated"],
            },
        )
    )
    return {
        "scan_id": scan_id,
        "bucket": bucket,
        "prefix": prefix,
        "policy": policy,
        "classification": overall.value,
        "scanned_keys": result["scanned_keys"],
        "skipped": result["skipped"],
        "truncated": result["truncated"],
        "matches": match_dicts,
    }
