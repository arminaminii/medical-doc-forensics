"""v5 Production-Grade Real-World Hardening tests:
- Native PDF stacked ['/FlateDecode', '/DCTDecode'] XObject peeling (zero PDFium upscaling)
- Mechanical laser-drum / photocopy banding vs normal dark table rules
- Banding suppression & shadow_results audit logging for BND-10 / ERP-08
- Bimodal warm-table guard (warm-lit full sheets keep paper_coverage ~ 1.0)
- Blue & red wet-stamp detection and ink saturation variance
- Built-in QR / barcode decoder fallback
- Independent 3rd output axis (Assessability: sufficient / partial / insufficient)
"""

from __future__ import annotations

import io
import unittest
import zlib
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
import pypdf
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from docforensics.config import Settings
from docforensics.core.enums import AssessabilityVerdict
from docforensics.pipeline.context import JobContext
from docforensics.pipeline.orchestrator import ForensicOrchestrator
from docforensics.plugins.l2_preprocess_v4 import segment_paper_and_subdocs
from docforensics.plugins.l2_preprocess_v5 import (
    analyze_stamps_and_seals,
    compute_page_assessability,
    detect_occlusion_and_edge_clipping,
    detect_printer_banding,
    extract_native_pdf_xobject_image,
    read_barcodes_and_qr,
    render_suspicious_only_heatmap,
)


def _build_flate_dct_pdf(width: int = 320, height: int = 480) -> tuple[bytes, bytes]:
    """Create a synthetic PDFsharp-style PDF with stacked ['/FlateDecode', '/DCTDecode'] XObject."""
    rng = np.random.default_rng(42)
    arr = rng.integers(210, 248, size=(height, width, 3), dtype=np.uint8)
    cv2.putText(arr, "LAB REPORT 1404/12/27", (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (25, 25, 25), 2)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="JPEG", quality=85)
    jpeg_bytes = buf.getvalue()
    flated = zlib.compress(jpeg_bytes)

    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=595, height=842)

    img_stream = DecodedStreamObject()
    img_stream.set_data(flated)
    img_stream[NameObject("/Type")] = NameObject("/XObject")
    img_stream[NameObject("/Subtype")] = NameObject("/Image")
    img_stream[NameObject("/Width")] = NumberObject(width)
    img_stream[NameObject("/Height")] = NumberObject(height)
    img_stream[NameObject("/ColorSpace")] = NameObject("/DeviceRGB")
    img_stream[NameObject("/BitsPerComponent")] = NumberObject(8)
    img_stream[NameObject("/Filter")] = ArrayObject([NameObject("/FlateDecode"), NameObject("/DCTDecode")])

    img_ref = writer._add_object(img_stream)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/XObject"): DictionaryObject({NameObject("/Im0"): img_ref})}
    )

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue(), jpeg_bytes


class TestV5Production(unittest.TestCase):
    def test_native_flate_dct_xobject_peeling(self) -> None:
        pdf_bytes, orig_jpeg = _build_flate_dct_pdf(width=305, height=620)
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        rgb, raw_jpeg, filters, count = extract_native_pdf_xobject_image(reader.pages[0])

        self.assertEqual(count, 1)
        self.assertEqual(filters, ["FlateDecode", "DCTDecode"])
        self.assertIsNotNone(raw_jpeg)
        self.assertEqual(raw_jpeg, orig_jpeg)
        self.assertIsNotNone(rgb)
        self.assertEqual(rgb.shape, (620, 305, 3))

    def test_printer_banding_distinguishes_drum_streaks_from_table_lines(self) -> None:
        # 1. Clean invoice with 4 normal dark horizontal table lines -> NOT printer banding
        clean_form = np.full((640, 480), 240, dtype=np.uint8)
        for y in (120, 220, 320, 420):
            clean_form[y : y + 2, 30:450] = 30
        res_clean = detect_printer_banding(clean_form)
        self.assertFalse(res_clean["has_printer_banding"])

        # 2. Photocopy with shaded gray background + 6 white missing-toner laser-drum streaks
        banded = np.full((640, 480), 165, dtype=np.uint8)
        for y in (90, 160, 240, 330, 410, 500):
            banded[y : y + 3, 20:460] = 248
        res_banded = detect_printer_banding(banded)
        self.assertTrue(res_banded["has_printer_banding"])
        self.assertGreaterEqual(res_banded["banding_lines"], 5)

    def test_bimodal_warm_table_guard_preserves_warm_lit_sheet(self) -> None:
        # Full warm-tinted indoor-lit sheet (slightly warm LAB b* = 138 everywhere, no background border)
        warm_sheet = np.full((600, 450, 3), (225, 215, 192), dtype=np.uint8)
        cv2.putText(warm_sheet, "GENETIC LAB REPORT", (40, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (30, 30, 30), 2)
        seg = segment_paper_and_subdocs(warm_sheet)
        self.assertGreaterEqual(seg["paper_coverage"], 0.95)
        self.assertFalse(seg["is_multi_document"])

    def test_wet_stamp_blue_and_red_detection(self) -> None:
        img = np.full((500, 500, 3), 245, dtype=np.uint8)
        paper_mask = np.ones((500, 500), dtype=np.uint8) * 255
        # Draw a blue circular wet stamp + red rectangular stamp
        cv2.circle(img, (150, 200), 42, (30, 60, 210), 4)
        cv2.circle(img, (150, 200), 28, (55, 85, 225), 2)
        cv2.rectangle(img, (300, 160), (410, 230), (210, 35, 45), 4)

        res = analyze_stamps_and_seals(img, paper_mask)
        self.assertGreaterEqual(res["stamp_count"], 2)
        colors = {s["color"] for s in res["stamps"]}
        self.assertIn("blue", colors)
        self.assertIn("red", colors)

    def test_edge_clipping_and_assessability_verdicts(self) -> None:
        # Narrow 300px thermal slip with clipped bottom -> INSUFFICIENT
        narrow = np.full((600, 300), 230, dtype=np.uint8)
        narrow[596:600, 30:270] = 20  # ink clipped at bottom border
        occ = detect_occlusion_and_edge_clipping(narrow, np.ones_like(narrow) * 255, [])
        self.assertIn("bottom", occ["clipped_edges"])

        a_insuff = compute_page_assessability(
            width=300,
            height=600,
            quality_score=0.45,
            features={
                "sub_docs": [],
                "paper_coverage": 1.0,
                "is_multi_document": False,
                "has_printer_banding": True,
                "banding_severity": 0.8,
                "edge_clipping_detected": True,
                "low_contrast_faded": True,
                "overlap_risk": False,
            },
        )
        self.assertEqual(a_insuff["verdict"], AssessabilityVerdict.INSUFFICIENT.value)

        # Clean high-res page -> SUFFICIENT
        a_suff = compute_page_assessability(
            width=1200,
            height=1600,
            quality_score=0.92,
            features={
                "sub_docs": [],
                "paper_coverage": 1.0,
                "is_multi_document": False,
                "has_printer_banding": False,
                "banding_severity": 0.0,
                "clipped_edges": [],
                "is_low_contrast_faded": False,
                "overlap_risk": False,
            },
        )
        self.assertEqual(a_suff["verdict"], AssessabilityVerdict.SUFFICIENT.value)

    def test_qr_decoder_safe_fallback_on_blank_image(self) -> None:
        blank = np.full((200, 200), 255, dtype=np.uint8)
        res = read_barcodes_and_qr(blank)
        self.assertIsInstance(res, list)
        self.assertEqual(len(res), 0)

    def test_orchestrator_end_to_end_populates_assessability_and_native_xobject(self) -> None:
        pdf_bytes, _ = _build_flate_dct_pdf(width=305, height=620)
        settings = Settings()
        orch = ForensicOrchestrator(settings)
        ctx = JobContext(
            job_id="v5-e2e-test",
            raw_bytes=pdf_bytes,
            original_path=Path("synthetic_thermal.pdf"),
            safe_ext=".pdf",
            settings=settings,
        )
        rep = orch.run_job(ctx)
        self.assertIsNotNone(rep.assessability)
        self.assertIn(rep.assessability.verdict, (AssessabilityVerdict.PARTIAL, AssessabilityVerdict.INSUFFICIENT))
        self.assertEqual(len(rep.pages), 1)
        self.assertEqual(rep.pages[0].width, 305)
        self.assertEqual(rep.pages[0].height, 620)
        self.assertTrue(ctx.pages[0].features.get("native_pdf_image_extracted"))


    def test_suspicious_only_heatmap_and_suspicion_percent(self) -> None:
        from types import SimpleNamespace
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fixtures

        # 1. Empty findings -> None (no heatmap on clean pages)
        self.assertIsNone(render_suspicious_only_heatmap(400, 400, []))

        # 2. One suspicious bbox -> transparent (alpha=0) outside, non-zero alpha inside
        finding = SimpleNamespace(bbox=[100, 100, 200, 200], severity="high")
        png_bytes = render_suspicious_only_heatmap(400, 400, [finding])
        self.assertIsNotNone(png_bytes)
        im = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
        arr = np.array(im)
        self.assertEqual(int(arr[10, 10, 3]), 0)
        self.assertEqual(int(arr[350, 350, 3]), 0)
        self.assertGreater(int(arr[150, 150, 3]), 100)

        # 3. End-to-end: clean vs tampered suspicion_percent & suspicious_heatmap
        settings = Settings()
        orch = ForensicOrchestrator(settings)
        clean_ctx = JobContext(
            job_id="v5-hm-clean",
            raw_bytes=fixtures.make_clean_jpeg_no_exif(),
            original_path=Path("clean.jpg"),
            safe_ext=".jpg",
            settings=settings,
        )
        clean_rep = orch.run_job(clean_ctx)
        self.assertEqual(clean_rep.suspicion_percent, 0.0)
        self.assertIsNone(clean_rep.probability)
        self.assertNotIn("suspicious_heatmap", clean_rep.pages[0].artifacts)
        self.assertNotIn("ela_map", clean_rep.pages[0].artifacts)

        tamp_ctx = JobContext(
            job_id="v5-hm-tamp",
            raw_bytes=fixtures.make_tile_boundary_tampered_png(),
            original_path=Path("tamp.png"),
            safe_ext=".png",
            settings=settings,
        )
        tamp_rep = orch.run_job(tamp_ctx)
        self.assertGreaterEqual(tamp_rep.suspicion_percent, 50.0)
        self.assertIsNone(tamp_rep.probability)
        self.assertIn("suspicious_heatmap", tamp_rep.pages[0].artifacts)


if __name__ == "__main__":
    unittest.main()
