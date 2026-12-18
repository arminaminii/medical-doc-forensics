"""Comprehensive tests for v2 enhancements: Fast-Path, SHA-256 Cache, Vectorized L4, Webhooks, Retention, Persian FAR, Feedback, Calibration & ONNX."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from docforensics.api.app import create_app
from docforensics.config import Settings
from docforensics.core.enums import RuleStatus
from docforensics.core.schemas import Finding
from docforensics.pipeline.calibration import CalibrationModel, CalibrationProfile
from docforensics.pipeline.context import JobContext
from docforensics.pipeline.orchestrator import ForensicOrchestrator
from docforensics.plugins.l3_typography import _check_jalali_dates, _detect_intra_token_mixed_digits
from docforensics.plugins.l5_onnx_runner import OnnxForensicRunner
from docforensics.storage.cache import ForensicCache
from docforensics.storage.database import ForensicDatabase
from docforensics.storage.local import LocalObjectStore
from docforensics.worker.outbox_relay import OutboxRelay, sign_webhook_payload, verify_webhook_signature
from docforensics.worker.retention import RetentionCleaner
from tests import fixtures


class TestV2Enhancements(unittest.TestCase):
    def test_fast_path_early_exit_skips_heavy_stages_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = fixtures.make_clean_jpeg_no_exif()
            p = root / "clean.jpg"
            p.write_bytes(data)
            settings = Settings(
                storage_dir=root / "st",
                db_path=root / "t.db",
                enable_early_exit=True,
                audit_sample_rate=0.0,
            )
            orch = ForensicOrchestrator(settings)
            rep = orch.run_job(JobContext(job_id="fast-1", raw_bytes=data, original_path=p, safe_ext=".jpg", settings=settings))
            decisions = {d["stage"]: d["decision"] for d in rep.gate_decisions}
            self.assertEqual(decisions.get("L4"), "skipped_fast_path")
            self.assertEqual(decisions.get("L5"), "skipped_fast_path")
            # L7 policy still runs even on fast path
            self.assertTrue(any(r.rule_id == "QLT-02" for r in rep.rule_results))

    def test_sha256_cache_hits_across_different_idempotency_keys(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = Settings(storage_dir=root / "st", db_path=root / "api.db", enable_sha256_cache=True)
            app = create_app(cfg)
            client = TestClient(app)
            data = fixtures.make_clean_jpeg_no_exif()

            r1 = client.post("/v1/jobs", files={"file": ("a.jpg", data, "image/jpeg")}, headers={"Idempotency-Key": "k1"})
            self.assertEqual(r1.status_code, 202)
            self.assertEqual(app.state.cache.hits, 0)

            r2 = client.post("/v1/jobs", files={"file": ("b.jpg", data, "image/jpeg")}, headers={"Idempotency-Key": "k2"})
            self.assertEqual(r2.status_code, 202)
            self.assertEqual(app.state.cache.hits, 1)
            self.assertNotEqual(r1.json()["job_id"], r2.json()["job_id"])

            rep2 = client.get(f"/v1/jobs/{r2.json()['job_id']}/report")
            self.assertEqual(rep2.status_code, 200)
            self.assertEqual(rep2.json()["job_id"], r2.json()["job_id"])

    def test_hmac_webhook_and_outbox_relay(self) -> None:
        secret = "super-secret-key"
        body = b'{"job_id":"j1","status":"complete"}'
        sig = sign_webhook_payload(body, secret)
        self.assertTrue(verify_webhook_signature(body, secret, sig))
        self.assertFalse(verify_webhook_signature(body, "wrong", sig))

        with tempfile.TemporaryDirectory() as td:
            db = ForensicDatabase(Path(td) / "relay.db")
            db.enqueue_outbox_event(
                "j1",
                "job.completed.webhook",
                {"webhook_url": "https://example.invalid/hook", "body": {"job_id": "j1"}},
            )
            delivered = []

            def fake_sender(url, raw, headers, timeout):
                delivered.append((url, raw, headers))
                return 200

            relay = OutboxRelay(db, webhook_secret=secret, webhook_sender=fake_sender)
            stats = relay.poll_once()
            self.assertEqual(stats["dispatched"], 1)
            self.assertEqual(len(delivered), 1)
            self.assertTrue(verify_webhook_signature(delivered[0][1], secret, delivered[0][2]["X-DocForensics-Signature"]))
            # Polling again yields 0 pending
            self.assertEqual(relay.poll_once()["polled"], 0)

    def test_retention_cleaner_purges_expired_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = ForensicDatabase(root / "ret.db")
            store = LocalObjectStore(root / "st")
            obj_key, sha = store.save_original("old-job", b"bytes", ".jpg")
            db.create_job_with_outbox(
                job_id="old-job", idempotency_key="ik-old", sha256=sha,
                byte_length=5, safe_ext=".jpg", object_key=obj_key,
            )
            # Backdate received_at by 60 days
            old_ts = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
            with db._connect() as conn:
                conn.execute("UPDATE jobs SET received_at = ? WHERE job_id = ?", (old_ts, "old-job"))
                conn.commit()

            cleaner = RetentionCleaner(db, store, retention_days=30)
            res = cleaner.purge_expired()
            self.assertEqual(res["purged"], 1)
            self.assertIsNone(db.get_job("old-job"))

    def test_persian_mixed_numerals_and_jalali_date_validation(self) -> None:
        self.assertEqual(_detect_intra_token_mixed_digits(["۱۲۳۴", "500,000", "۱۲5,000"]), ["۱۲5,000"])
        self.assertEqual(_check_jalali_dates("تاریخ ۱۴03/13/40 و 1403/06/31 و 1403/12/31"), ["1403/13/40", "1403/12/31"])
        self.assertEqual(_check_jalali_dates("تاریخ ۱۴۰۳/۰۵/۲۵"), [])

    def test_expert_feedback_and_preview_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            app = create_app(Settings(storage_dir=root / "st", db_path=root / "fb.db"))
            client = TestClient(app)
            data = fixtures.make_clean_jpeg_no_exif()
            r = client.post("/v1/jobs", files={"file": ("doc.jpg", data, "image/jpeg")})
            jid = r.json()["job_id"]

            prev = client.get(f"/v1/jobs/{jid}/preview")
            self.assertEqual(prev.status_code, 200)
            self.assertEqual(prev.headers["content-type"], "image/png")

            fb = client.post(
                f"/v1/jobs/{jid}/feedback",
                json={"verdict": "false_positive", "reviewer_note": "Clean clinic receipt"},
            )
            self.assertEqual(fb.status_code, 201)
            lst = client.get(f"/v1/jobs/{jid}/feedback")
            self.assertEqual(len(lst.json()["feedback"]), 1)

    def test_calibration_model_null_by_default_and_calibrated_when_loaded(self) -> None:
        uncal = CalibrationModel.load(None)
        f = Finding(page=1, size=[100, 100], bbox=[0, 0, 10, 10], field="amount", rules=["BND-10", "ERP-08"], severity="high")
        self.assertIsNone(uncal.predict_probability([f]))

        with tempfile.TemporaryDirectory() as td:
            cal_file = Path(td) / "cal.json"
            CalibrationModel(version="pilot-v1", calibrated=True, default_profile=CalibrationProfile()).save(cal_file)
            loaded = CalibrationModel.load(cal_file)
            prob = loaded.predict_probability([f])
            self.assertIsNotNone(prob)
            self.assertTrue(0.0 <= prob <= 1.0)

    def test_onnx_runner_graceful_fallback_without_weights(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = OnnxForensicRunner(Path(td), batch_size=4)
            img = np.zeros((64, 64, 3), dtype=np.uint8)
            self.assertIsNone(runner.score_rgb_batch("trufor.onnx", [img]))


if __name__ == "__main__":
    unittest.main()
