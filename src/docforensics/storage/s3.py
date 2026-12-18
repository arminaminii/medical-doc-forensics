"""S3 / MinIO immutable object store implementation (Section 2 & 10).

Strictly separates `originals/` (write-once, never overwritten), `derivatives/`,
and `quarantine/` prefixes inside the configured bucket, with local temp caching
for read-only native parser access.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

from .base import ObjectStore
from .local import LocalObjectStore


class S3ObjectStore(ObjectStore):
    """Production S3/MinIO object store implementing the immutable ObjectStore contract."""

    def __init__(
        self,
        bucket: str,
        *,
        endpoint_url: Optional[str] = None,
        region_name: str = "us-east-1",
        access_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        prefix: str = "",
        cache_dir: Optional[Path] = None,
        client: Any = None,
    ) -> None:
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.cache_dir = Path(cache_dir or (Path(tempfile.gettempdir()) / "docforensics_s3_cache"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        if client is not None:
            self._client = client
        else:
            try:
                import boto3  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "boto3 is required for S3ObjectStore. Install with `pip install boto3`."
                ) from exc
            self._client = boto3.client(
                "s3",
                endpoint_url=endpoint_url or None,
                region_name=region_name,
                aws_access_key_id=access_key or None,
                aws_secret_access_key=secret_key or None,
            )

    def _key(self, *parts: str) -> str:
        clean = [p.strip("/") for p in parts if p and p.strip("/")]
        if self.prefix:
            clean.insert(0, self.prefix)
        return "/".join(clean)

    def _object_exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def save_original(self, job_id: str, data: bytes, safe_ext: str) -> tuple[str, str]:
        sha = hashlib.sha256(data).hexdigest()
        ext = safe_ext if safe_ext.startswith(".") else (f".{safe_ext}" if safe_ext else "")
        key = self._key("originals", f"{job_id}{ext}")
        # Write-once immutability guard: never overwrite an existing original object
        if not self._object_exists(key):
            self._client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                Metadata={"job_id": job_id, "sha256": sha, "immutable": "true"},
            )
        return key, sha

    def read_original(self, object_key: str) -> bytes:
        resp = self._client.get_object(Bucket=self.bucket, Key=object_key)
        body = resp["Body"]
        return body.read() if hasattr(body, "read") else bytes(body)

    def get_original_path(self, object_key: str) -> Path:
        safe_name = hashlib.sha256(object_key.encode("utf-8")).hexdigest() + Path(object_key).suffix
        local_path = self.cache_dir / safe_name
        if not local_path.exists():
            data = self.read_original(object_key)
            local_path.write_bytes(data)
            try:
                os.chmod(local_path, 0o444)
            except OSError:
                pass
        return local_path

    def quarantine_original(self, job_id: str, object_key: str) -> str:
        data = self.read_original(object_key)
        q_key = self._key("quarantine", f"{job_id}{Path(object_key).suffix}")
        self._client.put_object(
            Bucket=self.bucket,
            Key=q_key,
            Body=data,
            Metadata={"job_id": job_id, "quarantined": "true"},
        )
        return q_key

    def save_derivative(self, job_id: str, name: str, data: bytes) -> str:
        safe_name = Path(name).name
        key = self._key("derivatives", job_id, safe_name)
        self._client.put_object(Bucket=self.bucket, Key=key, Body=data)
        return key

    def read_derivative(self, job_id: str, name: str) -> bytes:
        safe_name = Path(name).name
        key = self._key("derivatives", job_id, safe_name)
        resp = self._client.get_object(Bucket=self.bucket, Key=key)
        body = resp["Body"]
        return body.read() if hasattr(body, "read") else bytes(body)

    def delete_job_objects(self, job_id: str) -> None:
        for zone in ("originals", "derivatives", "quarantine"):
            prefix = self._key(zone, job_id)
            resp = self._client.list_objects_v2(Bucket=self.bucket, Prefix=prefix)
            contents = resp.get("Contents") or []
            if contents:
                self._client.delete_objects(
                    Bucket=self.bucket,
                    Delete={"Objects": [{"Key": item["Key"]} for item in contents]},
                )


def build_object_store(settings: Any) -> ObjectStore:
    """Factory that selects S3ObjectStore when S3 bucket is configured, else LocalObjectStore."""
    bucket = getattr(settings, "s3_bucket", "") or os.getenv("DOCFORENSICS_S3_BUCKET", "")
    if bucket:
        return S3ObjectStore(
            bucket=bucket,
            endpoint_url=getattr(settings, "s3_endpoint_url", None) or os.getenv("DOCFORENSICS_S3_ENDPOINT"),
            region_name=getattr(settings, "s3_region", "us-east-1"),
            access_key=os.getenv("AWS_ACCESS_KEY_ID") or os.getenv("MINIO_ROOT_USER"),
            secret_key=os.getenv("AWS_SECRET_ACCESS_KEY") or os.getenv("MINIO_ROOT_PASSWORD"),
            prefix=getattr(settings, "s3_prefix", ""),
        )
    return LocalObjectStore(settings.storage_dir)
