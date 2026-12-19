"""v6 Tests: Non-OCR Visual Forensics (BND-07), Persian 397-Rule Catalog, and Django 5 Backend."""

from __future__ import annotations

import io
import json
import os
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from docforensics.config import get_settings
from docforensics.core.persian_catalog import describe_rule_fa, enrich_report_persian
from docforensics.core.registry import RuleRegistry
from docforensics.plugins.l4_visual_forensics_v6 import detect_non_ocr_digital_paste_anomalies


def _make_color_scanned_receipt(with_digital_paste: bool = False) -> np.ndarray:
    """Synthesize a color-scanned thermal receipt with natural warm/cool chromatic ink noise."""
    rng = np.random.default_rng(42)
    h, w = 520, 320
    # Warm off-white paper with slight chromatic variation
    img = np.full((h, w, 3), [250, 249, 246], dtype=np.uint8)
    noise = rng.integers(-2, 3, size=(h, w, 3))
    img = np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)

    # Genuine thermal lines with natural slight chromatic ink tint (R!=G!=B)
    for y in range(60, 440, 26):
        cv2.putText(
            img,
            f"LINE {y} RX-99210 1404/07/08",
            (22, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (38, 42, 47),  # natural non-zero chroma (~9)
            1,
            cv2.LINE_AA,
        )

    if with_digital_paste:
        # Erase a field with pure neutral white and paste pure neutral gray (R=G=B) digital text
        cv2.rectangle(img, (130, 175), (255, 222), (255, 255, 255), -1)
        cv2.putText(
            img,
            "2269871021",
            (138, 198),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            (40, 40, 40),  # exact R=G=B neutral digital paste
            1,
            cv2.LINE_AA,
        )
        cv2.putText(
            img,
            "FORGED NAME",
            (138, 216),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.46,
            (45, 45, 45),
            1,
            cv2.LINE_AA,
        )
    return img


class TestV6VisualAndPersian(unittest.TestCase):
    def test_non_ocr_digital_paste_detects_neutral_gray_patch(self) -> None:
        clean_rgb = _make_color_scanned_receipt(with_digital_paste=False)
        forged_rgb = _make_color_scanned_receipt(with_digital_paste=True)

        clean_hits = detect_non_ocr_digital_paste_anomalies(clean_rgb)
        forged_hits = detect_non_ocr_digital_paste_anomalies(forged_rgb)

        self.assertEqual(clean_hits, [], "Clean color-scanned receipt must not trigger BND-07")
        self.assertGreaterEqual(len(forged_hits), 1, "Digitally pasted neutral-gray field must trigger BND-07")
        bx1, by1, bx2, by2 = forged_hits[0]["bbox"]
        # Ensure detected box overlaps the forged region (130, 175, 255, 222)
        self.assertTrue(bx2 > 130 and bx1 < 255 and by2 > 175 and by1 < 222)

    def test_non_ocr_skips_true_monochrome_scans(self) -> None:
        gray = np.full((300, 300), 250, dtype=np.uint8)
        cv2.putText(gray, "MONOCHROME", (40, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.8, 30, 2)
        mono_rgb = np.stack([gray, gray, gray], axis=-1)
        self.assertEqual(detect_non_ocr_digital_paste_anomalies(mono_rgb), [])

    def test_persian_catalog_covers_all_397_rules(self) -> None:
        cfg = get_settings()
        reg = RuleRegistry(cfg.rules_catalog_path)
        rules = reg.all_rules()
        self.assertEqual(len(rules), 397)
        for r in rules:
            info = describe_rule_fa(r.id, getattr(r, 'name', ''))
            self.assertTrue(info["title_fa"])
            self.assertTrue(info["family_fa"])
            self.assertTrue(info["desc_fa"])

    def test_enrich_report_persian_formats_findings(self) -> None:
        sample = {
            "job_id": "test-fa-1",
            "content": "suspicious",
            "origin": "unknown",
            "capture_path": "scan",
            "suspicion_percent": 52.0,
            "probability": None,
            "assessability": {"verdict": "sufficient", "reasons": []},
            "findings": [
                {
                    "page": 1,
                    "rules": ["BND-07"],
                    "severity": "moderate",
                    "bbox": [154, 217, 208, 253],
                    "alternative": "pure_grayscale_patch_or_heavy_desaturation",
                }
            ],
            "rule_results": [
                {
                    "rule_id": "BND-07",
                    "page": 1,
                    "status": "observed",
                    "bbox": [154, 217, 208, 253],
                    "raw_value": {
                        "ink_chroma": 0.0,
                        "neighbor_ink_chroma": 2.05,
                        "chroma_ratio": 0.024,
                    },
                }
            ],
        }
        enriched = enrich_report_persian(sample)
        ps = enriched["persian_summary"]
        self.assertIn("هشدار", ps["headline_fa"])
        self.assertEqual(len(ps["findings_fa"]), 1)
        self.assertIn("کروماتیک", ps["findings_fa"][0]["title_fa"])
        self.assertIn("2.05", ps["findings_fa"][0]["explanation_fa"])


class TestV6DjangoBackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root = Path(__file__).resolve().parents[1]
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp.settings")
        import django
        from django.core.management import call_command

        django.setup()
        call_command("migrate", verbosity=0)

    def test_django_dashboard_rules_and_analyze_flow(self) -> None:
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import Client

        client = Client()

        # 1. Dashboard renders modern Persian RTL UI with Django badge
        r_home = client.get("/")
        self.assertEqual(r_home.status_code, 200)
        html = r_home.content.decode("utf-8")
        self.assertIn("سامانه تحلیل اصالت و جرم‌شناسی اسناد درمانی", html)
        self.assertIn("Django 5 + DocForensics v6", html)

        # 2. Health & 397 Persian rules catalog
        r_health = client.get("/health")
        self.assertEqual(r_health.status_code, 200)
        hdata = r_health.json()
        self.assertEqual(hdata["backend"], "django")
        self.assertEqual(hdata["rules_loaded"], 397)

        r_rules = client.get("/v1/rules")
        self.assertEqual(r_rules.status_code, 200)
        rdata = r_rules.json()
        self.assertEqual(rdata["total"], 397)
        self.assertIn("title_fa", rdata["rules"][0])

        # 3. Upload forged receipt -> detect BND-07, Persian report, preview, heatmap & feedback
        forged_rgb = _make_color_scanned_receipt(with_digital_paste=True)
        buf = io.BytesIO()
        Image.fromarray(forged_rgb).save(buf, format="PNG")
        uploaded = SimpleUploadedFile("forged_receipt.png", buf.getvalue(), content_type="image/png")

        r_post = client.post("/v1/jobs", {"file": uploaded})
        self.assertEqual(r_post.status_code, 202)
        job_id = r_post.json()["job_id"]

        r_rep = client.get(f"/v1/jobs/{job_id}/report")
        self.assertEqual(r_rep.status_code, 200)
        rep = r_rep.json()
        self.assertIn(rep["content"], ("suspicious", "localized_change"))
        self.assertGreaterEqual(rep["suspicion_percent"], 45.0)
        self.assertIn("persian_summary", rep)
        self.assertGreaterEqual(len(rep["persian_summary"]["findings_fa"]), 1)

        # Preview & suspicious-only heatmap artifact
        r_prev = client.get(f"/v1/jobs/{job_id}/preview?page=1")
        self.assertEqual(r_prev.status_code, 200)
        self.assertEqual(r_prev["Content-Type"], "image/png")

        hm_name = rep["pages"][0]["artifacts"].get("suspicious_heatmap") or rep["pages"][0]["artifacts"].get("heatmap")
        self.assertTrue(hm_name)
        r_hm = client.get(f"/v1/jobs/{job_id}/artifacts/{hm_name}")
        self.assertEqual(r_hm.status_code, 200)
        hm_pil = Image.open(io.BytesIO(r_hm.content))
        self.assertEqual(hm_pil.mode, "RGBA")

        # Expert review feedback
        r_fb = client.post(
            f"/v1/jobs/{job_id}/feedback",
            data=json.dumps({"verdict": "confirmed_tampering", "reviewer_note": "جعل کد ملی تایید شد"}),
            content_type="application/json",
        )
        self.assertEqual(r_fb.status_code, 201)
        r_fb_list = client.get(f"/v1/jobs/{job_id}/feedback")
        self.assertEqual(r_fb_list.status_code, 200)
        self.assertEqual(len(r_fb_list.json()["feedback"]), 1)


if __name__ == "__main__":
    unittest.main()
