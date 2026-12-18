"""v4 Real-World Medical Document Forensics tests:
- Algorithmic Gregorian <-> Jalali calendar conversion & intra-file cross-calendar date sync
- 90-degree rotated mobile document auto-orientation vs upright stability
- Warm wooden table multi-document paper segmentation & clean-white scan preservation
- Blue ballpoint pen / wet stamp ink detection
"""

from __future__ import annotations

import unittest

import cv2
import numpy as np

from docforensics.plugins.l2_preprocess_v4 import (
    cross_check_intra_file_dates,
    detect_handwriting_and_pen_ink,
    detect_orientation_degrees,
    gregorian_to_jalali,
    segment_paper_and_subdocs,
)


class TestV4RealWorld(unittest.TestCase):
    def test_gregorian_to_jalali_and_cross_calendar_check(self) -> None:
        self.assertEqual(gregorian_to_jalali(2026, 3, 18), (1404, 12, 27))
        self.assertEqual(gregorian_to_jalali(2025, 3, 21), (1404, 1, 1))

        sample_text = "AUTO REFRACTOMETER DATE: 2026/03/18 | فاکتور عینک تاریخ ۱۴۰۴/۱۲/۲۷ مبلغ ۱۴۰۰۰۰۰۰ ریال"
        res = cross_check_intra_file_dates(sample_text)
        self.assertIn("2026/03/18", res["gregorian_dates"])
        self.assertIn("1404/12/27", res["jalali_dates"])
        self.assertEqual(res["consistent_cross_calendar_dates"], ["1404/12/27"])

    def test_orientation_detection_90_deg_vs_upright(self) -> None:
        # Synthesize an upright document with clear horizontal printed text lines
        img = np.full((600, 450), 245, dtype=np.uint8)
        for row in range(60, 540, 36):
            cv2.putText(
                img,
                "PATIENT PRESCRIPTION OD -3.25 OS -3.50 2026/03/18",
                (25, row),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                25,
                1,
                cv2.LINE_AA,
            )
        deg_up, _ = detect_orientation_degrees(img)
        self.assertEqual(deg_up, 0)

        # Rotate 90 deg CCW (sideways mobile photo) -> detector must request 90 deg CW correction
        rotated = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
        deg_rot, method = detect_orientation_degrees(rotated)
        self.assertEqual(deg_rot, 90)
        self.assertEqual(method, "word_component_axis_90")

    def test_warm_table_multi_document_segmentation(self) -> None:
        # Warm light-beige wooden table background (RGB ~ 232, 224, 206 -> warm LAB b > 130, sat >= 10)
        canvas = np.full((640, 480, 3), (232, 224, 206), dtype=np.uint8)
        # Place 2 distinct cool-white physical sheets on the table
        canvas[60:280, 50:420] = (210, 216, 225)   # Sheet 1 (prescription)
        canvas[330:580, 70:410] = (212, 218, 226)  # Sheet 2 (invoice)

        seg = segment_paper_and_subdocs(canvas)
        self.assertTrue(seg["has_table_background"])
        self.assertTrue(seg["is_multi_document"])
        self.assertEqual(len(seg["sub_docs"]), 2)
        self.assertLess(seg["paper_coverage"], 0.85)
        self.assertGreater(seg["paper_coverage"], 0.35)

    def test_clean_digital_scan_not_segmented_as_table(self) -> None:
        clean_white = np.full((640, 480, 3), 252, dtype=np.uint8)
        cv2.putText(clean_white, "INVOICE 1404/12/27", (40, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (20, 20, 20), 2)
        seg = segment_paper_and_subdocs(clean_white)
        self.assertFalse(seg["has_table_background"])
        self.assertFalse(seg["is_multi_document"])
        self.assertEqual(seg["paper_coverage"], 1.0)

    def test_blue_ballpoint_ink_detection(self) -> None:
        sheet = np.full((400, 400, 3), (235, 238, 242), dtype=np.uint8)
        # Draw blue ballpoint strokes + blue stamp circle (RGB blue: 35, 70, 185)
        cv2.circle(sheet, (200, 200), 45, (35, 70, 185), 4)
        cv2.line(sheet, (80, 100), (320, 100), (30, 65, 180), 4)
        mask = np.ones((400, 400), dtype=bool)
        ink = detect_handwriting_and_pen_ink(sheet, mask)
        self.assertTrue(ink["has_pen_or_stamp_ink"])
        self.assertGreater(ink["blue_ink_ratio"], 0.0025)


if __name__ == "__main__":
    unittest.main()
