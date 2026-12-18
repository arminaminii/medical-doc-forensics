"""Tests for v3 Expert Workbench: GET /v1/jobs history, multi-page preview, UI features, and batch_eval.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from docforensics.api.app import create_app
from docforensics.config import Settings
from scripts.batch_eval import evaluate_directory
from tests import fixtures


class TestV3Workbench(unittest.TestCase):
    def test_list_jobs_endpoint_and_multipage_preview(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            app = create_app(Settings(storage_dir=root / "st", db_path=root / "wb.db"))
            client = TestClient(app)

            r1 = client.post("/v1/jobs", files={"file": ("clean.jpg", fixtures.make_clean_jpeg_no_exif(), "image/jpeg")})
            self.assertEqual(r1.status_code, 202)
            jid = r1.json()["job_id"]

            lst = client.get("/v1/jobs?limit=10")
            self.assertEqual(lst.status_code, 200)
            jobs = lst.json()["jobs"]
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["job_id"], jid)
            self.assertEqual(jobs[0]["content"], "no_evidence")

            # Preview with explicit page=1 works cleanly
            prev = client.get(f"/v1/jobs/{jid}/preview?page=1")
            self.assertEqual(prev.status_code, 200)
            self.assertEqual(prev.headers["content-type"], "image/png")

            # Dashboard HTML includes workbench panels
            ui = client.get("/")
            self.assertEqual(ui.status_code, 200)
            self.assertIn("پرونده‌های بررسی‌شده اخیر", ui.text)
            self.assertIn("کاوشگر قوانین اجراشده", ui.text)
            self.assertIn("window.print()", ui.text)

    def test_batch_eval_labeled_directory_metrics_and_csv(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "clean").mkdir()
            (root / "tampered").mkdir()
            (root / "clean" / "ok1.jpg").write_bytes(fixtures.make_clean_jpeg_no_exif())
            (root / "tampered" / "t10.png").write_bytes(fixtures.make_tile_boundary_tampered_png())
            out_csv = root / "eval.csv"

            summary = evaluate_directory(root, workers=2, fast_path=False, out_csv=out_csv)
            self.assertEqual(summary["total_files"], 2)
            self.assertTrue(out_csv.exists())
            lm = summary["labeled_metrics"]
            self.assertEqual(lm["clean_count"], 1)
            self.assertEqual(lm["tampered_count"], 1)
            self.assertEqual(lm["fpr"], 0.0)
            self.assertEqual(lm["tpr"], 1.0)


if __name__ == "__main__":
    unittest.main()
