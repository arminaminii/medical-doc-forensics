"""Unit tests for production extensions: S3/MinIO, PostgreSQL factory, pyHanko hook, HEIC gate, CI & Grafana."""

from __future__ import annotations

import ast
import io
import json
import tempfile
import unittest
from pathlib import Path

from docforensics.config import Settings
from docforensics.core.enums import JobStatus
from docforensics.pipeline.context import JobContext
from docforensics.pipeline.orchestrator import ForensicOrchestrator
from docforensics.plugins.l0_ingestion import detect_magic_signature, register_heif_support
from docforensics.plugins.l1_provenance import ProvenancePlugin
from docforensics.storage.database import ForensicDatabase
from docforensics.storage.local import LocalObjectStore
from docforensics.storage.postgres import PG_SCHEMA_SQL, build_database
from docforensics.storage.s3 import S3ObjectStore, build_object_store


class _InMemoryS3Client:
    """Minimal boto3 S3 client double for deterministic offline testing."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.put_calls: int = 0

    def head_object(self, Bucket: str, Key: str):
        if (Bucket, Key) not in self.objects:
            raise KeyError("NotFound")
        return {"ContentLength": len(self.objects[(Bucket, Key)])}

    def put_object(self, Bucket: str, Key: str, Body: bytes, Metadata=None):
        self.put_calls += 1
        self.objects[(Bucket, Key)] = Body
        return {"ETag": "mock"}

    def get_object(self, Bucket: str, Key: str):
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def list_objects_v2(self, Bucket: str, Prefix: str):
        items = [{"Key": k} for (b, k) in self.objects if b == Bucket and k.startswith(Prefix)]
        return {"Contents": items}

    def delete_objects(self, Bucket: str, Delete: dict):
        for obj in Delete.get("Objects", []):
            self.objects.pop((Bucket, obj["Key"]), None)
        return {"Deleted": Delete.get("Objects", [])}


class TestProductionExtensions(unittest.TestCase):
    def test_s3_object_store_immutability_and_zones(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mock_client = _InMemoryS3Client()
            store = S3ObjectStore(
                bucket="forensics-bucket",
                prefix="tenant-a",
                cache_dir=Path(td),
                client=mock_client,
            )
            key, sha = store.save_original("job-1", b"original-bytes", ".pdf")
            self.assertEqual(key, "tenant-a/originals/job-1.pdf")
            self.assertEqual(mock_client.put_calls, 1)

            # Write-once immutability: second save with same key must NOT overwrite
            key2, _ = store.save_original("job-1", b"tampered-bytes", ".pdf")
            self.assertEqual(key2, key)
            self.assertEqual(mock_client.put_calls, 1)
            self.assertEqual(store.read_original(key), b"original-bytes")

            # Local read-only cache path
            local_p = store.get_original_path(key)
            self.assertTrue(local_p.exists())
            self.assertEqual(local_p.read_bytes(), b"original-bytes")

            # Derivatives & quarantine isolation
            d_key = store.save_derivative("job-1", "ela_map.png", b"png-data")
            self.assertEqual(d_key, "tenant-a/derivatives/job-1/ela_map.png")
            self.assertEqual(store.read_derivative("job-1", "ela_map.png"), b"png-data")

            q_key = store.quarantine_original("job-1", key)
            self.assertEqual(q_key, "tenant-a/quarantine/job-1.pdf")

            # Retention deletion removes all zones for job-1
            store.delete_job_objects("job-1")
            self.assertEqual(len(mock_client.objects), 0)

    def test_storage_and_database_factories_default_locally(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            settings = Settings(storage_dir=root / "st", db_path=root / "app.db", database_url="")
            self.assertIsInstance(build_object_store(settings), LocalObjectStore)
            self.assertIsInstance(build_database(settings), ForensicDatabase)
            self.assertIn("CREATE TABLE IF NOT EXISTS rule_runs", PG_SCHEMA_SQL)

    def test_heic_feature_flag_gating_and_magic_detection(self) -> None:
        fake_heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
        self.assertEqual(detect_magic_signature(fake_heic), "image/heic")
        # register_heif_support returns bool gracefully whether pillow-heif is installed or not
        self.assertIsInstance(register_heif_support(), bool)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p = root / "sample.heic"
            p.write_bytes(fake_heic)
            # Disabled by default -> UNSUPPORTED
            s_off = Settings(storage_dir=root / "s1", db_path=root / "d1.db", enable_heic=False)
            rep_off = ForensicOrchestrator(s_off).run_job(
                JobContext(job_id="heic_off", raw_bytes=fake_heic, original_path=p, safe_ext=".heic", settings=s_off)
            )
            self.assertEqual(rep_off.status, JobStatus.UNSUPPORTED)

    def test_provenance_pyhanko_hook_safe_fallback(self) -> None:
        # Even on minimal PDF bytes without pyhanko installed, _verify_with_pyhanko degrades cleanly
        res = ProvenancePlugin._verify_with_pyhanko(b"%PDF-1.4\n%%EOF")
        self.assertIsInstance(res, list)

    def test_devops_assets_valid(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        # Grafana dashboard valid JSON
        dash = json.loads((repo_root / "config/grafana/dashboards/docforensics-overview.json").read_text("utf-8"))
        self.assertEqual(dash["uid"], "docforensics-overview")
        self.assertGreaterEqual(len(dash["panels"]), 4)
        # Alembic migration valid Python AST
        mig_src = (repo_root / "migrations/versions/0001_initial_schema.py").read_text("utf-8")
        ast.parse(mig_src)
        # CI workflow exists
        ci_txt = (repo_root / ".github/workflows/ci.yml").read_text("utf-8")
        self.assertIn("unittest discover", ci_txt)


if __name__ == "__main__":
    unittest.main()
