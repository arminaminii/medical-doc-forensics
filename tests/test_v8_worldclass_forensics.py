"""v8 Tests: World-Class Fraud & Forensics Sub-Rules (48 rules), Vectorized Visual Detectors, SIU Medical Audits & Speed."""

from __future__ import annotations

import unittest
from pathlib import Path

import cv2
import numpy as np

from docforensics.core.registry import RuleRegistry
from docforensics.pipeline.context import TextBox
from docforensics.plugins.l3_medical_fraud_v8 import (
    audit_barcode_vs_printed_tracking,
    audit_duplicate_drug_billing,
    audit_medical_council_license,
    audit_mixed_script_numeric_injection,
)
from docforensics.plugins.l4_forensics_v8 import (
    audit_wet_stamp_authenticity,
    compute_dhash64,
    detect_orb_copymove_clones,
    detect_srm_noise_residual_anomalies,
    detect_whiteout_erasure_boxes,
    hamming_distance64,
)


def _tb(text: str, bbox: tuple[int, int, int, int]) -> TextBox:
    return TextBox(text_raw=text, text_norm=text, bbox=bbox, confidence=0.95)


class TestV8WorldClassForensics(unittest.TestCase):
    def test_v8_registry_loads_48_subrules_while_keeping_397_base(self) -> None:
        cat_path = Path(__file__).resolve().parents[1] / "config" / "rules_catalog.json"
        reg = RuleRegistry(cat_path)
        self.assertEqual(reg.total_count, 397)
        self.assertEqual(reg.v8_subrules_count, 48)
        self.assertEqual(len(reg.v8_domains()), 8)
        ids = {r["id"] for r in reg.v8_subrules()}
        self.assertEqual(len(ids), 48)
        self.assertIn("V8-IMI-02", ids)
        self.assertIn("V8-NOI-01", ids)
        self.assertIn("V8-CPI-01", ids)
        self.assertIn("V8-MED-06", ids)
        self.assertIn("V8-BAR-01", ids)

    def test_v8_whiteout_erasure_box_detection(self) -> None:
        rng = np.random.default_rng(42)
        # Grainy scanned paper background (mean ~225, std ~9)
        paper = np.clip(rng.normal(225.0, 9.0, (400, 500)), 0, 255).astype(np.uint8)
        # Clean paper -> 0 hits
        self.assertEqual(detect_whiteout_erasure_boxes(paper), [])

        # Tamper: paint a flat pure-white erasure rectangle over a field
        tampered = paper.copy()
        tampered[150:190, 180:310] = 255
        hits = detect_whiteout_erasure_boxes(tampered)
        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0]["subrule_id"], "V8-IMI-02")

    def test_v8_srm_ai_inpainting_smoothing_detection(self) -> None:
        rng = np.random.default_rng(7)
        # Grainy scan (mean 200, std 12)
        scan = np.clip(rng.normal(200.0, 12.0, (384, 384)), 0, 255).astype(np.uint8)
        self.assertEqual(detect_srm_noise_residual_anomalies(scan), [])

        # Tamper: replace one 64x64 patch with heavily smoothed AI-inpainted gradient
        tampered = scan.copy()
        gx = np.linspace(190, 210, 64, dtype=np.float32)
        tampered[128:192, 128:192] = np.tile(gx, (64, 1)).astype(np.uint8)
        hits = detect_srm_noise_residual_anomalies(tampered)
        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0]["subrule_id"], "V8-NOI-04")

    def test_v8_orb_copymove_clone_and_dhash_duplicate_page(self) -> None:
        rng = np.random.default_rng(99)
        page = np.full((420, 420), 235, dtype=np.uint8)
        # Create a rich textured synthetic stamp/seal patch
        stamp = np.clip(rng.normal(180.0, 55.0, (80, 80)), 20, 240).astype(np.uint8)
        cv2.circle(stamp, (40, 40), 32, 40, 3)
        cv2.putText(stamp, "RX", (18, 52), cv2.FONT_HERSHEY_SIMPLEX, 1.1, 20, 2)
        page[40:120, 40:120] = stamp
        # Single stamp -> no clone
        self.assertEqual(detect_orb_copymove_clones(page), [])

        # Clone exact stamp to another location
        cloned = page.copy()
        cloned[240:320, 250:330] = stamp
        hits = detect_orb_copymove_clones(cloned)
        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0]["subrule_id"], "V8-CPI-01")
        self.assertGreaterEqual(hits[0]["ncc"], 0.88)

        # dHash duplicate page check
        h1 = compute_dhash64(page)
        h2 = compute_dhash64(page.copy())
        self.assertEqual(hamming_distance64(h1, h2), 0)

    def test_v8_digital_flat_stamp_vs_natural_wet_stamp(self) -> None:
        rgb = np.full((240, 240, 3), 240, dtype=np.uint8)
        # Flat opaque digital PNG stamp (zero hue/sat/val variation)
        cv2.circle(rgb, (120, 120), 45, (30, 60, 210), 6)
        hits = audit_wet_stamp_authenticity(rgb, [(60, 60, 180, 180)])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["subrule_id"], "V8-STP-01")

        # Natural wet ink stamp with realistic paper-grain & ink-density variation
        rng = np.random.default_rng(11)
        wet = rgb.copy().astype(np.int16)
        wet += rng.integers(-22, 23, size=wet.shape)
        wet = np.clip(wet, 0, 255).astype(np.uint8)
        self.assertEqual(audit_wet_stamp_authenticity(wet, [(60, 60, 180, 180)]), [])

    def test_v8_siu_medical_fraud_rules(self) -> None:
        # 1. Mixed-script numeric injection (V8-IMI-06)
        mixed_boxes = [_tb("39,00۰,000", (50, 100, 140, 120))]
        m_hits = audit_mixed_script_numeric_injection(mixed_boxes)
        self.assertEqual(len(m_hits), 1)
        self.assertEqual(m_hits[0]["subrule_id"], "V8-IMI-06")

        # 2. Implausible Medical Council ID (V8-MED-02)
        lic_boxes = [_tb("نظام پزشکی: 00000", (100, 80, 260, 100))]
        l_hits = audit_medical_council_license(lic_boxes)
        self.assertEqual(len(l_hits), 1)
        self.assertEqual(l_hits[0]["subrule_id"], "V8-MED-02")
        self.assertEqual(audit_medical_council_license([_tb("نظام پزشکی: 33330", (100, 80, 260, 100))]), [])

        # 3. Duplicate drug billing (V8-MED-06)
        dup_boxes = [
            _tb("OMEPRAZOLE 20MG TAB", (200, 100, 360, 118)),
            _tb("896,000", (50, 100, 120, 118)),
            _tb("OMEPRAZOLE 20MG TAB", (200, 140, 360, 158)),
            _tb("896,000", (50, 140, 120, 158)),
        ]
        d_hits = audit_duplicate_drug_billing(dup_boxes)
        self.assertEqual(len(d_hits), 1)
        self.assertEqual(d_hits[0]["subrule_id"], "V8-MED-06")

        # 4. Barcode vs printed serial mismatch (V8-BAR-01)
        bc_boxes = [_tb("سریال سند: 1936139", (120, 60, 280, 80))]
        b_hits = audit_barcode_vs_printed_tracking(bc_boxes, [{"format": "CODE128", "data": "9998887"}])
        self.assertEqual(len(b_hits), 1)
        self.assertEqual(b_hits[0]["subrule_id"], "V8-BAR-01")
        self.assertEqual(
            audit_barcode_vs_printed_tracking(bc_boxes, [{"format": "CODE128", "data": "1936139"}]),
            [],
        )

    def test_v8_tinted_coverup_strip_on_white_background(self) -> None:
        # Pure bright white scanned form (254)
        page = np.full((420, 500), 254, dtype=np.uint8)
        cv2.putText(page, "Patient Name:", (280, 140), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 25, 2)
        self.assertEqual(detect_whiteout_erasure_boxes(page), [])

        # Forger paints a slightly off-white/gray cover-up strip (242) and writes new text on top
        tampered = page.copy()
        tampered[115:155, 80:255] = 242
        cv2.putText(tampered, "4210359874", (95, 145), cv2.FONT_HERSHEY_SIMPLEX, 0.75, 20, 2)
        hits = detect_whiteout_erasure_boxes(tampered)
        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0]["mode"], "tinted_coverup_on_white_bg")
        self.assertGreaterEqual(hits[0]["luminance_jump"], 7.0)


    def test_v82_non_pricing_fraud_detectors(self) -> None:
        from docforensics.pipeline.context import PageContext
        from docforensics.plugins.l3_medical_fraud_v8 import (
            audit_identity_completeness_and_cropping,
            audit_therapeutic_duplication_siu,
            gregorian_to_jalali,
        )

        # 1. Exact Gregorian -> Jalali conversion (2026-03-18 == 1404/12/27)
        self.assertEqual(gregorian_to_jalali(2026, 3, 18), (1404, 12, 27))

        # 2. SIU Same-Class Therapeutic Duplication (dual SSRI: Fluoxetine + Escitalopram)
        ssri_boxes = [
            _tb("FLUOXETINE HCL 20MG", (100, 100, 300, 120)),
            _tb("CAP 20MG", (310, 100, 380, 120)),
            _tb("ESCITALOPRAM 20MG", (100, 220, 300, 240)),
            _tb("TAB", (310, 220, 360, 240)),
        ]
        td_hits = audit_therapeutic_duplication_siu(ssri_boxes)
        self.assertEqual(len(td_hits), 1)
        self.assertEqual(td_hits[0]["subrule_id"], "V8-MED-10")
        self.assertEqual(td_hits[0]["therapeutic_class"], "SSRI_ANTIDEPRESSANT")

        # 3. Strategic top-edge cropping & blank patient name field (V8-MED-09)
        cropped_img = np.full((500, 400), 245, dtype=np.uint8)
        cropped_img[:18, 40:360] = 30  # dense dark ink right at top edge
        pctx = PageContext(page_number=1, gray=cropped_img)
        pctx.ocr_text_boxes = [
            _tb("APIXABAN 5MG TABLT", (40, 80, 240, 100)),
            _tb("METFORMIN 500MG TABLET", (40, 130, 260, 150)),
            _tb("ATORVASTATIN 20MG TABLET", (40, 180, 260, 200)),
            _tb("تعداد: 100", (280, 80, 360, 100)),
            _tb("بیمه: تامین اجتماعی", (100, 30, 300, 50)),
            _tb("نام بیمار:", (240, 55, 340, 72)),
        ]
        cid_hits = audit_identity_completeness_and_cropping(pctx)
        self.assertGreaterEqual(len(cid_hits), 1)
        self.assertEqual(cid_hits[0]["subrule_id"], "V8-MED-09")


if __name__ == "__main__":
    unittest.main()
