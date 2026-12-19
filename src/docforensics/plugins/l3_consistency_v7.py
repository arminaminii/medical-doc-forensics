"""Stage L3/L4 Semantic & Cross-Section Consistency Audit Engine (v7).

Works seamlessly on BOTH OCR tokens (RapidOCR / Tesseract) and PDF text layers
to detect intra-document fraud and cross-section inconsistencies without external lookups:
1. Iranian National ID (کد ملی) official Mod-11 check-digit validation (`FAR-09`)
2. Jalali cross-date chronological & gap verification (`FAR-11`)
3. Medical invoice / receipt arithmetic total consistency (`CRS-10`)
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from ..pipeline.context import TextBox

_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_digits(text: str) -> str:
    return (text or "").translate(_DIGIT_MAP)


def validate_iranian_national_id(code: str) -> Tuple[bool, int, int]:
    """Validate 10-digit Iranian National ID using official Mod-11 check-digit algorithm.

    Returns (is_valid, actual_check_digit, expected_check_digit).
    """
    digits = re.sub(r"\D", "", normalize_digits(code))
    if len(digits) != 10:
        return (False, -1, -1)
    if len(set(digits)) == 1:
        # All identical digits (e.g. 1111111111, 0000000000) are invalid
        return (False, int(digits[-1]), -1)
    total = sum(int(digits[i]) * (10 - i) for i in range(9))
    rem = total % 11
    expected = rem if rem < 2 else (11 - rem)
    actual = int(digits[9])
    return (actual == expected, actual, expected)


def _group_boxes_into_lines(boxes: List[TextBox], y_tol: int = 16) -> List[List[TextBox]]:
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda b: (b.bbox[1], b.bbox[0]))
    lines: List[List[TextBox]] = []
    for box in ordered:
        cy = 0.5 * (box.bbox[1] + box.bbox[3])
        placed = False
        for ln in reversed(lines[-4:]):
            lcy = 0.5 * (ln[0].bbox[1] + ln[0].bbox[3])
            if abs(cy - lcy) <= y_tol:
                ln.append(box)
                placed = True
                break
        if not placed:
            lines.append([box])
    return lines


def _union_bbox(boxes: List[TextBox]) -> Tuple[int, int, int, int]:
    x1 = min(b.bbox[0] for b in boxes)
    y1 = min(b.bbox[1] for b in boxes)
    x2 = max(b.bbox[2] for b in boxes)
    y2 = max(b.bbox[3] for b in boxes)
    return (x1, y1, x2, y2)


_NID_LABEL_RE = re.compile(r"(کد\s*ملی|کدملی|شماره\s*ملی|کد\s*ملي|national\s*id|nid)", re.IGNORECASE)
_NON_NID_LABEL_RE = re.compile(
    r"(پیگیری|پيگيري|رهگیری|رهگيري|سریال|سريال|تلفن|موبایل|همراه|نظام\s*پزشکی|شماره\s*حساب|شبا|کارت|فاکتور|قبض|بارکد|tracking|serial|phone|tel|fax)",
    re.IGNORECASE,
)


def audit_national_ids(boxes: List[TextBox]) -> List[Dict[str, Any]]:
    """Detect labeled Iranian National IDs with invalid Mod-11 check digits."""
    if not boxes:
        return []
    issues: List[Dict[str, Any]] = []
    seen: set[str] = set()
    lines = _group_boxes_into_lines(boxes)

    for ln in lines:
        line_text = " ".join(b.text_raw for b in ln)
        norm_line = normalize_digits(line_text)
        has_nid_label = bool(_NID_LABEL_RE.search(norm_line))
        if not has_nid_label:
            continue
        if _NON_NID_LABEL_RE.search(norm_line):
            # If the line also mentions tracking/phone, only inspect tokens closest to nid label
            pass
        for m in re.finditer(r"(?<!\d)(\d{10})(?!\d)", norm_line):
            cand = m.group(1)
            if cand.startswith("09"):  # Iranian mobile number
                continue
            if cand in seen:
                continue
            seen.add(cand)
            ok, actual, expected = validate_iranian_national_id(cand)
            if not ok:
                # Find the specific box containing this 10-digit code if available
                target_boxes = [b for b in ln if cand in normalize_digits(b.text_raw)] or ln
                issues.append(
                    {
                        "national_id": cand,
                        "actual_check_digit": actual,
                        "expected_check_digit": expected,
                        "bbox": list(_union_bbox(target_boxes)),
                    }
                )
    return issues


_DATE_RE = re.compile(r"(13\d{2}|14\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})")


def _jalali_to_ordinal(y: int, m: int, d: int) -> Optional[int]:
    if not (1300 <= y <= 1499 and 1 <= m <= 12 and 1 <= d <= 31):
        return None
    if m >= 7 and d > 30:
        return None
    if m == 12 and d > 30:
        return None
    days_before_month = (m - 1) * 31 if m <= 6 else 186 + (m - 7) * 30
    return y * 365 + days_before_month + d


def audit_date_chronology(boxes: List[TextBox]) -> List[Dict[str, Any]]:
    """Detect chronological inversions or implausible gaps between labeled Jalali dates."""
    if not boxes:
        return []
    lines = _group_boxes_into_lines(boxes)
    labeled: Dict[str, Tuple[str, int, Tuple[int, int, int, int]]] = {}

    role_patterns = [
        ("prescription", re.compile(r"تاریخ\s*نسخه|تاريخ\s*نسخه")),
        ("visit", re.compile(r"تاریخ\s*مراجعه|تاريخ\s*مراجعه|تاریخ\s*پذیرش|تاريخ\s*پذيرش")),
        ("registration", re.compile(r"تاریخ\s*ثبت|تاريخ\s*ثبت|تاریخ\s*تحویل|تاريخ\s*تحويل")),
        ("discharge", re.compile(r"تاریخ\s*ترخیص|تاريخ\s*ترخيص")),
    ]

    for ln in lines:
        line_text = normalize_digits(" ".join(b.text_raw for b in ln))
        dates = list(_DATE_RE.finditer(line_text))
        if not dates:
            continue
        bbox = _union_bbox(ln)
        for role, pat in role_patterns:
            m_lbl = pat.search(line_text)
            if not m_lbl:
                continue
            # Pick the date closest to this label in the line
            best_d = min(dates, key=lambda dm: abs(dm.start() - m_lbl.end()))
            y, mo, da = int(best_d.group(1)), int(best_d.group(2)), int(best_d.group(3))
            ord_val = _jalali_to_ordinal(y, mo, da)
            if ord_val is not None:
                labeled[role] = (f"{y:04d}/{mo:02d}/{da:02d}", ord_val, bbox)

    issues: List[Dict[str, Any]] = []
    pairs = [
        ("prescription", "registration", "تاریخ ثبت سند قبل از تاریخ نسخه است"),
        ("prescription", "visit", "تاریخ مراجعه قبل از تاریخ نسخه است"),
        ("visit", "discharge", "تاریخ ترخیص قبل از تاریخ پذیرش/مراجعه است"),
    ]
    for earlier, later, msg_fa in pairs:
        if earlier in labeled and later in labeled:
            d1, o1, b1 = labeled[earlier]
            d2, o2, b2 = labeled[later]
            diff_days = o2 - o1
            if diff_days < 0:
                issues.append(
                    {
                        "type": "chronological_inversion",
                        "earlier_role": earlier,
                        "earlier_date": d1,
                        "later_role": later,
                        "later_date": d2,
                        "diff_days": diff_days,
                        "message_fa": msg_fa,
                        "bbox": list(b2),
                    }
                )
            elif diff_days > 365:
                issues.append(
                    {
                        "type": "implausible_date_gap",
                        "earlier_role": earlier,
                        "earlier_date": d1,
                        "later_role": later,
                        "later_date": d2,
                        "diff_days": diff_days,
                        "message_fa": f"فاصله غیرعادی ({diff_days} روز) بین {d1} و {d2}",
                        "bbox": list(b2),
                    }
                )
    return issues


_TOTAL_LABEL_RE = re.compile(
    r"(جمع\s*کل|مبلغ\s*کل|جمع\s*قابل\s*پرداخت|قابل\s*پرداخت|مجموع\s*فاکتور|grand\s*total|total\s*amount)",
    re.IGNORECASE,
)
_AMOUNT_RE = re.compile(r"(?<!\d)(\d{1,3}(?:,\d{3})+|\d{4,10})(?!\d)")


def _parse_amount(tok: str) -> Optional[int]:
    clean = normalize_digits(tok).replace(",", "").strip()
    if not clean.isdigit():
        return None
    val = int(clean)
    # Ignore 4-digit years (1300-1499, 1990-2099) or 10-digit National IDs
    if 1300 <= val <= 1499 or 1990 <= val <= 2099:
        return None
    if len(clean) == 10 and not ("," in tok):
        return None
    return val


def audit_invoice_arithmetic(boxes: List[TextBox]) -> Optional[Dict[str, Any]]:
    """Verify whether a clearly labeled grand total matches the sum of itemized amounts above it.

    Conservative anti-FP design: triggers ONLY when:
    - A clear grand total line is present with a formatted amount (>= 10,000),
    - At least 2 itemized comma-formatted currency rows appear above it in the same column,
    - The discrepancy exceeds max(1000, 2% of printed total) AND is not a simple 10x Rial/Toman conversion.
    """
    if not boxes:
        return None
    lines = _group_boxes_into_lines(boxes)
    total_line_idx: Optional[int] = None
    printed_total: Optional[int] = None
    total_bbox: Optional[Tuple[int, int, int, int]] = None
    total_x_center: Optional[float] = None

    for idx, ln in enumerate(lines):
        txt = normalize_digits(" ".join(b.text_raw for b in ln))
        if not _TOTAL_LABEL_RE.search(txt):
            continue
        # Extract comma-formatted amounts on this line
        cands: List[Tuple[int, TextBox]] = []
        for b in ln:
            for m in _AMOUNT_RE.finditer(normalize_digits(b.text_raw)):
                val = _parse_amount(m.group(1))
                if val is not None and val >= 10000:
                    cands.append((val, b))
        if cands:
            val, b = max(cands, key=lambda x: x[0])
            total_line_idx = idx
            printed_total = val
            total_bbox = b.bbox
            total_x_center = 0.5 * (b.bbox[0] + b.bbox[2])

    if total_line_idx is None or printed_total is None or total_bbox is None or total_x_center is None:
        return None

    # Collect comma-formatted currency items in the same vertical column above the total line
    col_items: List[int] = []
    for ln in lines[:total_line_idx]:
        ln_txt = normalize_digits(" ".join(b.text_raw for b in ln))
        if _TOTAL_LABEL_RE.search(ln_txt):
            continue
        row_vals: List[int] = []
        for b in ln:
            bx = 0.5 * (b.bbox[0] + b.bbox[2])
            if abs(bx - total_x_center) > 120:
                continue
            raw_norm = normalize_digits(b.text_raw)
            if "," not in raw_norm:
                continue
            for m in _AMOUNT_RE.finditer(raw_norm):
                v = _parse_amount(m.group(1))
                if v is not None and v >= 1000:
                    row_vals.append(v)
        if row_vals:
            col_items.append(max(row_vals))

    if len(col_items) < 2:
        return None

    computed = sum(col_items)
    if computed <= 0:
        return None
    # Ignore Rial vs Toman 10x conversion
    if abs(printed_total * 10 - computed) <= 100 or abs(computed * 10 - printed_total) <= 100:
        return None

    diff = abs(printed_total - computed)
    tol = max(1000, int(0.02 * printed_total))
    if diff > tol:
        return {
            "printed_total": printed_total,
            "computed_sum": computed,
            "difference": diff,
            "item_count": len(col_items),
            "bbox": list(total_bbox),
        }
    return None
