"""v7 Tests: OCR + Cross-Section Semantic Consistency Engine (National ID, Dates, Invoice Totals)."""

from __future__ import annotations

import unittest

from docforensics.pipeline.context import TextBox
from docforensics.plugins.l3_consistency_v7 import (
    audit_date_chronology,
    audit_invoice_arithmetic,
    audit_national_ids,
    validate_iranian_national_id,
)


def _tb(text: str, bbox: tuple[int, int, int, int]) -> TextBox:
    return TextBox(text_raw=text, text_norm=text, bbox=bbox, confidence=0.95)


class TestV7ConsistencyEngine(unittest.TestCase):
    def test_iranian_national_id_mod11_catches_forged_11111_id(self) -> None:
        # Exact forged National ID from 11111.jpg: ۲۲۶۹۸۷۱۰۲۱ -> expected check digit is 2, not 1
        ok, actual, expected = validate_iranian_national_id("۲۲۶۹۸۷۱۰۲۱")
        self.assertFalse(ok)
        self.assertEqual(actual, 1)
        self.assertEqual(expected, 2)

        # Corrected check digit -> valid
        ok2, actual2, expected2 = validate_iranian_national_id("۲۲۶۹۸۷۱۰۲۲")
        self.assertTrue(ok2)
        self.assertEqual(actual2, 2)
        self.assertEqual(expected2, 2)

        # Repeated identical digits -> invalid
        ok3, _, _ = validate_iranian_national_id("1111111111")
        self.assertFalse(ok3)

    def test_audit_national_ids_on_persian_receipt_boxes(self) -> None:
        boxes = [
            _tb("کد ملی بیمار:", (200, 215, 290, 232)),
            _tb("۲۲۶۹۸۷۱۰۲۱", (150, 215, 198, 232)),
            _tb("تلفن همراه: 09123456789", (40, 260, 220, 276)),
        ]
        issues = audit_national_ids(boxes)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["national_id"], "2269871021")
        self.assertEqual(issues[0]["expected_check_digit"], 2)

        valid_boxes = [
            _tb("کد ملی بیمار:", (200, 215, 290, 232)),
            _tb("۲۲۶۹۸۷۱۰۲۲", (150, 215, 198, 232)),
        ]
        self.assertEqual(audit_national_ids(valid_boxes), [])

    def test_audit_date_chronology_detects_inversion(self) -> None:
        bad_boxes = [
            _tb("تاریخ نسخه: 1404/07/20", (40, 120, 220, 138)),
            _tb("تاریخ ثبت: 1404/06/25", (40, 150, 220, 168)),
        ]
        issues = audit_date_chronology(bad_boxes)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["type"], "chronological_inversion")

        good_boxes = [
            _tb("تاریخ نسخه: 1404/06/25", (40, 120, 220, 138)),
            _tb("تاریخ ثبت: 1404/07/08", (40, 150, 220, 168)),
        ]
        self.assertEqual(audit_date_chronology(good_boxes), [])

    def test_audit_invoice_arithmetic_detects_manipulated_total(self) -> None:
        # Three line items summing to 2,500,000 but printed grand total altered to 9,500,000
        forged_boxes = [
            _tb("ردیف ۱ دارو", (220, 100, 340, 118)),
            _tb("800,000", (50, 100, 130, 118)),
            _tb("ردیف ۲ دارو", (220, 130, 340, 148)),
            _tb("1,200,000", (50, 130, 130, 148)),
            _tb("ردیف ۳ دارو", (220, 160, 340, 178)),
            _tb("500,000", (50, 160, 130, 178)),
            _tb("جمع کل قابل پرداخت:", (200, 210, 340, 230)),
            _tb("9,500,000", (50, 210, 130, 230)),
        ]
        hit = audit_invoice_arithmetic(forged_boxes)
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["printed_total"], 9500000)
        self.assertEqual(hit["computed_sum"], 2500000)
        self.assertEqual(hit["difference"], 7000000)

        # Honest total -> None
        clean_boxes = forged_boxes[:-1] + [_tb("2,500,000", (50, 210, 130, 230))]
        self.assertIsNone(audit_invoice_arithmetic(clean_boxes))


if __name__ == "__main__":
    unittest.main()
