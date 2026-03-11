"""MinIO client helper for Bronze layer storage."""
import os
import json
import hashlib
from datetime import datetime
from minio import Minio
from io import BytesIO


def get_client():
    return Minio(
        endpoint=os.getenv("MINIO_ENDPOINT", "minio:9000"),
        access_key=os.getenv("MINIO_ROOT_USER", "minioadmin"),
        secret_key=os.getenv("MINIO_ROOT_PASSWORD", "minioadmin123"),
        secure=False,
    )


def write_bronze(source_name: str, data: dict | list, execution_date: str, batch_id: str) -> dict:
    """
    Write raw data to Bronze layer in MinIO.

    Returns metadata dict for the ingestion log.
    """
    client = get_client()
    bucket = "bronze"

    # Ensure bucket exists
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)

    # Serialize
    payload = json.dumps(data, default=str, ensure_ascii=False)
    payload_bytes = payload.encode("utf-8")
    payload_hash = hashlib.sha256(payload_bytes).hexdigest()

    # Path: bronze/clinicaltrials/2026-03-09/batch_001.json
    object_path = f"{source_name}/{execution_date}/{batch_id}.json"

    # Upload
    client.put_object(
        bucket_name=bucket,
        object_name=object_path,
        data=BytesIO(payload_bytes),
        length=len(payload_bytes),
        content_type="application/json",
    )

    record_count = len(data) if isinstance(data, list) else 1

    return {
        "source_name": source_name,
        "batch_id": batch_id,
        "record_count": record_count,
        "payload_hash": payload_hash,
        "minio_path": f"minio://{bucket}/{object_path}",
    }


def read_bronze(source_name: str, execution_date: str, batch_id: str) -> list | dict:
    """Read raw data from Bronze layer."""
    client = get_client()
    object_path = f"{source_name}/{execution_date}/{batch_id}.json"

    response = client.get_object("bronze", object_path)
    data = json.loads(response.read().decode("utf-8"))
    response.close()
    response.release_conn()
    return data


def list_bronze_files(source_name: str, execution_date: str) -> list:
    """List all files for a source on a given date."""
    client = get_client()
    prefix = f"{source_name}/{execution_date}/"
    objects = client.list_objects("bronze", prefix=prefix)
    return [obj.object_name for obj in objects]
