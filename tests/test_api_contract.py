"""HTTP API Contract Tests (Section 2: 202, Idempotency-Key 409, 413, 415, 429, report & artifacts)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from docforensics.api.app import create_app
from docforensics.config import Settings
from tests import fixtures


class TestAPIContract(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.settings = Settings(
            storage_dir=self.root / "storage",
            db_path=self.root / "api.db",
            max_file_bytes=512 * 1024,
            max_queue_depth=5,
        )
        self.app = create_app(self.settings)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_health_ui_rules_and_metrics(self) -> None:
        h = self.client.get("/health")
        self.assertEqual(h.status_code, 200)
        self.assertEqual(h.json()["rules_loaded"], 397)
        self.assertEqual(h.json()["l6_disabled_rules"], 7)

        r = self.client.get("/v1/rules?stage=7")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["total"], 15)

        m = self.client.get("/metrics")
        self.assertEqual(m.status_code, 200)

        ui = self.client.get("/")
        self.assertEqual(ui.status_code, 200)
        self.assertIn("سامانه تحلیل اصالت", ui.text)

    def test_post_job_idempotency_conflict_and_report_artifacts(self) -> None:
        img1 = fixtures.make_clean_jpeg_no_exif()
        img2 = fixtures.make_thermal_receipt()

        # First upload -> 202
        res1 = self.client.post(
            "/v1/jobs",
            headers={"Idempotency-Key": "key-001"},
            files={"file": ("receipt.jpg", img1, "image/jpeg")},
        )
        self.assertEqual(res1.status_code, 202)
        body1 = res1.json()
        self.assertFalse(body1["replayed"])
        job_id = body1["job_id"]

        # Exact replay with same key & content -> 202 replayed=True
        res_rep = self.client.post(
            "/v1/jobs",
            headers={"Idempotency-Key": "key-001"},
            files={"file": ("receipt.jpg", img1, "image/jpeg")},
        )
        self.assertEqual(res_rep.status_code, 202)
        self.assertTrue(res_rep.json()["replayed"])
        self.assertEqual(res_rep.json()["job_id"], job_id)

        # Same key with DIFFERENT content -> 409 Conflict
        res_conf = self.client.post(
            "/v1/jobs",
            headers={"Idempotency-Key": "key-001"},
            files={"file": ("other.png", img2, "image/png")},
        )
        self.assertEqual(res_conf.status_code, 409)

        # GET /v1/jobs/{id}
        st = self.client.get(f"/v1/jobs/{job_id}")
        self.assertEqual(st.status_code, 200)
        self.assertEqual(st.json()["pages"], 1)

        # GET /v1/jobs/{id}/report
        rep = self.client.get(f"/v1/jobs/{job_id}/report")
        self.assertEqual(rep.status_code, 200)
        rdata = rep.json()
        self.assertEqual(rdata["job_id"], job_id)
        self.assertIsNone(rdata["probability"])
        self.assertIn("noise_map", rdata["pages"][0]["artifacts"])

        # GET /v1/jobs/{id}/artifacts/{name}
        art_name = rdata["pages"][0]["artifacts"]["noise_map"]
        art = self.client.get(f"/v1/jobs/{job_id}/artifacts/{art_name}")
        self.assertEqual(art.status_code, 200)
        self.assertEqual(art.headers["content-type"], "image/png")

    def test_413_oversized_and_415_unsupported_and_429_backpressure(self) -> None:
        # 413 Payload Too Large
        big = b"\xff\xd8\xff" + b"A" * (self.settings.max_file_bytes + 100)
        r413 = self.client.post(
            "/v1/jobs",
            headers={"Idempotency-Key": "key-413"},
            files={"file": ("huge.jpg", big, "image/jpeg")},
        )
        self.assertEqual(r413.status_code, 413)

        # 415 Unsupported Media Type (e.g. DOCX / plain text)
        r415 = self.client.post(
            "/v1/jobs",
            headers={"Idempotency-Key": "key-415"},
            files={"file": ("notes.txt", b"hello world", "text/plain")},
        )
        self.assertEqual(r415.status_code, 415)

        # 429 Backpressure with Retry-After header
        bp_settings = Settings(
            storage_dir=self.root / "storage2",
            db_path=self.root / "api2.db",
            max_queue_depth=0,
            retry_after_seconds=45,
        )
        bp_client = TestClient(create_app(bp_settings))
        r429 = bp_client.post(
            "/v1/jobs",
            headers={"Idempotency-Key": "key-429"},
            files={"file": ("ok.jpg", fixtures.make_clean_jpeg_no_exif(), "image/jpeg")},
        )
        self.assertEqual(r429.status_code, 429)
        self.assertEqual(r429.headers.get("retry-after"), "45")


if __name__ == "__main__":
    unittest.main()
