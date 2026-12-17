"""Acceptance Test Suite covering all 14 scenarios T01-T14 from Guide.html Section 9."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docforensics.config import Settings
from docforensics.core.enums import CapturePath, ContentVerdict, JobStatus, OriginVerdict, RuleStatus
from docforensics.pipeline.context import JobContext
from docforensics.pipeline.orchestrator import ForensicOrchestrator
from docforensics.storage.database import ForensicDatabase
from docforensics.storage.local import LocalObjectStore
from docforensics.worker.tasks import execute_forensic_job
from tests import fixtures


class TestAcceptanceT01ToT14(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.settings = Settings(
            storage_dir=self.root / "storage",
            db_path=self.root / "test.db",
            max_file_bytes=2 * 1024 * 1024,
        )
        self.orch = ForensicOrchestrator(self.settings)

    def tearDown(self) -> None:
        self._td.cleanup()

    def _run_bytes(self, data: bytes, ext: str, job_id: str = "test-job"):
        p = self.root / f"{job_id}{ext}"
        p.write_bytes(data)
        ctx = JobContext(
            job_id=job_id,
            raw_bytes=data,
            original_path=p,
            safe_ext=ext,
            settings=self.settings,
        )
        return self.orch.run_job(ctx)

    def test_t01_healthy_photo_missing_exif_is_neutral(self) -> None:
        rep = self._run_bytes(fixtures.make_clean_jpeg_no_exif(), ".jpg", "t01")
        self.assertEqual(rep.status, JobStatus.COMPLETE)
        self.assertEqual(rep.content, ContentVerdict.NO_EVIDENCE)
        self.assertIsNone(rep.probability)
        self.assertTrue(any("QLT-02" in n for n in rep.policy_notes))

    def test_t02_uneven_lighting_printed_photo_no_false_tampering(self) -> None:
        rep = self._run_bytes(fixtures.make_uneven_lighting_photo(), ".jpg", "t02")
        self.assertEqual(rep.status, JobStatus.COMPLETE)
        self.assertIn(rep.content, (ContentVerdict.NO_EVIDENCE, ContentVerdict.INCONCLUSIVE))

    def test_t03_cropped_screenshot_in_pdf_capture_unknown(self) -> None:
        rep = self._run_bytes(fixtures.make_cropped_screenshot_pdf(), ".pdf", "t03")
        self.assertEqual(rep.status, JobStatus.COMPLETE)
        self.assertEqual(rep.pages[0].page_type.value, "raster")
        self.assertEqual(rep.capture_path, CapturePath.UNKNOWN)

    def test_t04_thermal_monochrome_receipt_disables_color_and_cfa(self) -> None:
        rep = self._run_bytes(fixtures.make_thermal_receipt(), ".png", "t04")
        self.assertEqual(rep.status, JobStatus.COMPLETE)
        clr01 = next(r for r in rep.rule_results if r.rule_id == "CLR-01")
        noi06 = next(r for r in rep.rule_results if r.rule_id == "NOI-06")
        self.assertEqual(clr01.status, RuleStatus.NOT_APPLICABLE)
        self.assertEqual(noi06.status, RuleStatus.NOT_APPLICABLE)

    def test_t05_incremental_pdf_digit_change_localized(self) -> None:
        rep = self._run_bytes(fixtures.make_incremental_pdf_digit_change(), ".pdf", "t05")
        self.assertEqual(rep.status, JobStatus.COMPLETE)
        self.assertEqual(rep.origin, OriginVerdict.PROCESSED)
        self.assertEqual(rep.content, ContentVerdict.LOCALIZED_CHANGE)
        self.assertTrue(any("REV-05" in f.rules for f in rep.findings))

    def test_t06_pdf_with_annotation_records_independent_visual_effect(self) -> None:
        rep = self._run_bytes(fixtures.make_signed_pdf_with_annotation(), ".pdf", "t06")
        self.assertEqual(rep.status, JobStatus.COMPLETE)
        pdf14 = next(r for r in rep.rule_results if r.rule_id == "PDF-14")
        self.assertEqual(pdf14.status, RuleStatus.OBSERVED)

    def test_t07_hidden_legacy_text_detected_without_intent_claim(self) -> None:
        rep = self._run_bytes(fixtures.make_hidden_text_pdf(), ".pdf", "t07")
        self.assertEqual(rep.status, JobStatus.COMPLETE)
        pdf12 = next(r for r in rep.rule_results if r.rule_id == "PDF-12")
        self.assertEqual(pdf12.status, RuleStatus.OBSERVED)
        self.assertEqual(rep.content, ContentVerdict.SUSPICIOUS)

    def test_t08_corrupted_or_oversized_file_quarantined_safely(self) -> None:
        corrupted = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 40  # truncated JPEG
        rep = self._run_bytes(corrupted, ".jpg", "t08_corrupt")
        self.assertEqual(rep.status, JobStatus.QUARANTINED)

        oversized = b"\xff\xd8\xff" + b"\x00" * (self.settings.max_file_bytes + 10)
        rep_big = self._run_bytes(oversized, ".jpg", "t08_big")
        self.assertEqual(rep_big.status, JobStatus.QUARANTINED)

    def test_t09_multipage_partial_fault_isolation(self) -> None:
        # Build 2-page PDF and simulate page 2 decode failure by injecting a failed PageContext check
        data = fixtures.make_cropped_screenshot_pdf()
        p = self.root / "t09.pdf"
        p.write_bytes(data)
        ctx = JobContext(job_id="t09", raw_bytes=data, original_path=p, safe_ext=".pdf", settings=self.settings)
        # Pre-seed a failed page 2 via monkeypatch after L1
        orig_run = self.orch.plugins["l1_pdf_structure"].run

        def _inject_failed_p2(c: JobContext) -> None:
            orig_run(c)
            from docforensics.pipeline.context import PageContext
            c.pages.append(PageContext(page_number=2, failed=True, error="simulated_corrupt_page_2"))

        self.orch.plugins["l1_pdf_structure"].run = _inject_failed_p2  # type: ignore
        try:
            rep = self.orch.run_job(ctx)
        finally:
            self.orch.plugins["l1_pdf_structure"].run = orig_run  # type: ignore

        self.assertEqual(rep.status, JobStatus.PARTIAL)
        self.assertEqual(rep.coverage.pages, 2)
        self.assertEqual(rep.coverage.failed, [2])

    def test_t10_tampered_patch_spanning_tile_boundary_detected(self) -> None:
        rep = self._run_bytes(fixtures.make_tile_boundary_tampered_png(), ".png", "t10")
        self.assertEqual(rep.status, JobStatus.COMPLETE)
        self.assertIn(rep.content, (ContentVerdict.SUSPICIOUS, ContentVerdict.LOCALIZED_CHANGE))
        self.assertTrue(len(rep.findings) >= 1)
        # Verify bbox overlaps the tampered 100..160 region in original_px
        bx = rep.findings[0].bbox
        self.assertLess(bx[0], 160)
        self.assertGreater(bx[2], 100)

    def test_t11_large_bold_amount_on_healthy_scan_no_false_positive(self) -> None:
        rep = self._run_bytes(fixtures.make_large_amount_healthy_scan(), ".png", "t11")
        self.assertEqual(rep.status, JobStatus.COMPLETE)
        self.assertEqual(rep.content, ContentVerdict.NO_EVIDENCE)

    def test_t12_duplicate_queue_delivery_is_idempotent(self) -> None:
        db = ForensicDatabase(self.settings.db_path)
        store = LocalObjectStore(self.settings.storage_dir)
        data = fixtures.make_clean_jpeg_no_exif()
        obj_key, sha = store.save_original("t12-job", data, ".jpg")
        db.create_job_with_outbox(
            job_id="t12-job", idempotency_key="idem-t12", sha256=sha,
            byte_length=len(data), safe_ext=".jpg", object_key=obj_key
        )
        r1 = execute_forensic_job("t12-job", settings=self.settings, db=db, store=store, orchestrator=self.orch)
        r2 = execute_forensic_job("t12-job", settings=self.settings, db=db, store=store, orchestrator=self.orch)
        self.assertEqual(r1.model_dump_json(), r2.model_dump_json())

    def test_t13_identical_bytes_different_filenames_identical_findings(self) -> None:
        data = fixtures.make_clean_jpeg_no_exif()
        r1 = self._run_bytes(data, ".jpg", "t13_a")
        r2 = self._run_bytes(data, ".jpeg", "t13_b")
        self.assertEqual(r1.sha256, r2.sha256)
        self.assertEqual(r1.origin, r2.origin)
        self.assertEqual(r1.content, r2.content)
        self.assertEqual(len(r1.findings), len(r2.findings))

    def test_t14_direct_screenshot_vs_display_recapture_separated(self) -> None:
        ss_bytes, rc_bytes = fixtures.make_direct_screenshot_vs_recapture()
        r_ss = self._run_bytes(ss_bytes, ".png", "t14_ss")
        r_rc = self._run_bytes(rc_bytes, ".jpg", "t14_rc")
        self.assertEqual(r_ss.capture_path, CapturePath.SCREENSHOT)
        self.assertEqual(r_rc.capture_path, CapturePath.SCREEN_RECAPTURE)


if __name__ == "__main__":
    unittest.main()
