"""Stage L3/L4 v8.2: Iranian Medical, Pharmacy & Insurance Non-Pricing Fraud Engine (SIU).

Covers v8/v8.2 Medical, Identity, Chronology & Cross-Field Sub-Rules (pricing/arithmetic disabled by policy):
- V8-IMI-06 (TYP-08): Mixed Latin/Persian digits or zero-width control chars inside single numeric/ID token.
- V8-MED-02 (FAR-10): Medical Council License (`شماره نظام پزشکی`) format & sanity validation.
- V8-MED-06 (CRS-09): Price-independent duplicate active drug billing on the same receipt (e.g. Apixaban x2).
- V8-MED-07 (CRS-05): Cross-page patient National ID consistency across multi-page claim PDFs.
- V8-MED-08 (CRS-12): Cross-page & multi-calendar (Jalali/Gregorian/2-digit year) date chronology audit.
- V8-MED-09 (CRS-08): Strategic header cropping, blank patient-name field & anonymous receipt detection.
- V8-MED-10 (CRS-09): SIU same-class therapeutic duplication (e.g. dual SSRI Fluoxetine + Escitalopram).
- V8-BAR-01 / V8-BAR-02: Decoded 1D barcode / QR payload vs. printed serial / tracking code cross-audit.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from ..pipeline.context import JobContext, PageContext, TextBox
from .l3_consistency_v7 import validate_iranian_national_id

_DIGIT_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _to_ascii_digits(s: str) -> str:
    return s.translate(_DIGIT_TRANS)


_PERSIAN_DIGITS = set("۰۱۲۳۴۵۶۷۸۹")
_ARABIC_DIGITS = set("٠١٢٣٤٥٦٧٨٩")
_ASCII_DIGITS = set("0123456789")
_INVISIBLE_CONTROLS = {"\u200c", "\u200d", "\u200e", "\u200f", "\u202a", "\u202b", "\u202c", "\ufeff"}

_MEDICAL_COUNCIL_LABEL_RE = re.compile(r"نظام\s*پزشکی|کد\s*نظام", re.I)
_TRACKING_LABEL_RE = re.compile(r"سریال\s*سند|کد\s*پیگیری|کد\s*رهگیری|شماره\s*پیگیری", re.I)
_DRUG_NAME_RE = re.compile(
    r"\b([A-Za-z]{4,}[A-Za-z0-9\-\s]{0,24}(?:TAB|CAP|MG|ML|VIAL|SYR|AMP|PEARL|DROP|GEL|CREAM|INSULIN)?)\b",
    re.I,
)
_PRICE_RE = re.compile(r"\b\d{1,3}(?:,\d{3})+\b")
_NID_LABEL_RE = re.compile(r"کد\s*ملی|شماره\s*ملی", re.I)
_PATIENT_NAME_LABEL_RE = re.compile(r"نام\s*(?:کامل\s*)?بیمار", re.I)
_TEN_DIGIT_RE = re.compile(r"(?<!\d)(\d{10})(?!\d)")

# Pharmacy / prescription receipt indicators (works on both Persian+English and English-only OCR)
_NON_RECEIPT_REPORT_RE = re.compile(
    r"(?:COLONOSCOPY|ENDOSCOPIST|SONOGRAPHY|CHROMOSOME\s*ANALYSIS|NEURAL\s*TUBE|UNREMARKABLE|FINAL\s*DIAGNOSIS)",
    re.I,
)

def _is_pharmacy_receipt(text: str) -> bool:
    if _NON_RECEIPT_REPORT_RE.search(text):
        return False
    return bool(_PHARMACY_RECEIPT_RE.search(text))

_PHARMACY_RECEIPT_RE = re.compile(
    r"(?:داروخانه|نسخه|سهم\s*بیمار|تعرفه|تعداد|TABLET|TABLT|TEBLT|CAPSULE|CAPSUL|INJECTION|PARENTERAL|SYRINGE|VAGINAL\s*CREAM|"
    r"FILGRASTIM|GRANISETRON|CARBOPLATIN|PACLITAXEL|BEVACIZUMAB|APIXABAN|FLUOXETINE|ESCITALOPRAM|ATORVASTATIN|"
    r"METFORMIN|OMEPRAZOLE|ESOMEPRAZOL|LANZOPRAZOLE|TELMISARTAN|CEFIXIME|AZITHROMYCIN|CLINDAMYCIN|PROGESTERONE|"
    r"PREDNISOLONE|GABAPENTI|LEFLUNOMID|TAMSULOSIN|CHLORDIAZ|DIMETHICONE|ENOXAPARIN|NOVAFEN|SUPRACAL|IMENAFZAR|DARUPARDAZAN|RAYANDARU)",
    re.I,
)

# Generic dosage/form/report words excluded from duplicate-drug matching
_NON_DRUG_WORDS = {
    "TABLET", "TABLETS", "TABLT", "TEBLT", "CAPSULE", "CAPSULES", "CAPSUL", "INJECTION", "PARENTERAL",
    "SYRINGE", "CREAM", "VAGINAL", "POWDER", "SOLUTION", "DROPS", "PEARL", "PHARMA", "HEALTHAID",
    "STRAGEN", "VITAMIN", "DOCTOR", "CLINIC", "REPORT", "COLONOSCOPY", "UNREMARKABLE", "RECTUM",
    "SIGMOID", "DESCENDING", "TRANSVERSE", "ASCENDING", "NORMAL", "ABNORMAL", "COMMENT", "COMMENTS",
    "METHOD", "SAMPLE", "SCREENING", "AMNIOTIC", "CHROMOSOME", "GENETIC", "FOUNDATION", "GENERATION",
    "CENTER", "HOSPITAL", "PATIENT", "REFERRAL", "PHYSICIAN", "DETAILS", "RESULT", "RESULTS",
    "DIAGNOSIS", "FINAL", "INTERNAL", "GRADE", "NEEDLE", "SUBMUCOSA", "POLYP", "REMOVED",
    "ENDOSCOPIST", "MEHRAN", "COMPREHENSIVE", "MEDICINE", "SPECIALITY", "IMENAFZAR", "DARUPARDAZAN",
    "RAYANDARU", "DRUGSTORE", "DIHYDRATE", "SUBCITRATE", "FOLATE", "ACID", "PLUS", "HIMALAYA",
    "ABIDI", "ACTIC", "DAANA", "ACTOVER", "INSULIN", "TOTAL", "AMOUNT", "SERIAL", "TRACKING",
}

# Curated SIU Clinical Pharmacological Classes for Same-Class Therapeutic Duplication (V8-MED-10)
_THERAPEUTIC_CLASSES: Dict[str, List[str]] = {
    "SSRI_ANTIDEPRESSANT": ["FLUOXETINE", "ESCITALOPRAM", "CITALOPRAM", "SERTRALINE", "PAROXETINE", "FLUVOXAMINE"],
    "PPI_ACID_SUPPRESSOR": ["OMEPRAZOLE", "ESOMEPRAZOL", "PANTOPRAZOLE", "LANSOPRAZOLE", "LANZOPRAZOLE", "RABEPRAZOLE"],
    "STATIN_LIPID": ["ATORVASTATIN", "ROSUVASTATIN", "SIMVASTATIN", "PRAVASTATIN", "LOVASTATIN"],
    "DOAC_ANTICOAGULANT": ["APIXABAN", "RIVAROXABAN", "DABIGATRAN", "EDOXABAN"],
    "NSAID_ANALGESIC": ["IBUPROFEN", "NAPROXEN", "DICLOFENAC", "CELECOXIB", "MELOXICAM", "INDOMETHACIN", "PIROXICAM"],
}


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> Tuple[int, int, int]:
    """Exact Kazimierz Borkowski Gregorian -> Jalali calendar conversion."""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + (365 * gy)
        + ((gy2 + 3) // 4)
        - ((gy2 + 99) // 100)
        + ((gy2 + 399) // 400)
        + gd
        + g_d_m[gm - 1]
    )
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)
    return (jy, jm, jd)


def _jalali_ord(y: int, m: int, d: int) -> Optional[int]:
    if not (1300 <= y <= 1499 and 1 <= m <= 12 and 1 <= d <= 31):
        return None
    if m >= 7 and d > 30:
        return None
    days_before = (m - 1) * 31 if m <= 6 else 186 + (m - 7) * 30
    return y * 365 + days_before + d


def audit_mixed_script_numeric_injection(boxes: List[TextBox]) -> List[Dict[str, Any]]:
    """V8-IMI-06 (TYP-08): Detect mixed Persian/Latin digits or invisible chars inside a single number/ID token."""
    issues: List[Dict[str, Any]] = []
    for b in boxes:
        raw = b.text_raw or ""
        if len(raw) < 4:
            continue
        for tok in raw.split():
            has_fa = any(c in _PERSIAN_DIGITS or c in _ARABIC_DIGITS for c in tok)
            has_en = any(c in _ASCII_DIGITS for c in tok)
            has_inv = any(c in _INVISIBLE_CONTROLS for c in tok)
            digits_only = "".join(c for c in _to_ascii_digits(tok) if c.isdigit())
            if len(digits_only) >= 4 and ((has_fa and has_en) or (has_inv and len(digits_only) >= 5)):
                issues.append(
                    {
                        "subrule_id": "V8-IMI-06",
                        "parent_rule": "TYP-08",
                        "token_raw": tok,
                        "mixed_digits": bool(has_fa and has_en),
                        "invisible_chars": bool(has_inv),
                        "bbox": list(b.bbox),
                    }
                )
    return issues[:4]


def audit_medical_council_license(boxes: List[TextBox]) -> List[Dict[str, Any]]:
    """V8-MED-02 (FAR-10): Validate Medical Council License (`شماره نظام پزشکی`) near its label."""
    issues: List[Dict[str, Any]] = []
    for idx, b in enumerate(boxes):
        txt = b.text_norm or b.text_raw or ""
        if not _MEDICAL_COUNCIL_LABEL_RE.search(txt):
            continue
        candidates = [txt]
        bx0, by0, bx1, by1 = b.bbox
        bcy = 0.5 * (by0 + by1)
        bh = max(10, by1 - by0)
        for j, nb in enumerate(boxes):
            if j == idx:
                continue
            ncy = 0.5 * (nb.bbox[1] + nb.bbox[3])
            if abs(ncy - bcy) <= bh * 1.4:
                candidates.append(nb.text_norm or nb.text_raw or "")
        joined = _to_ascii_digits(" ".join(candidates))
        nums = re.findall(r"\b\d+\b", joined)
        for n in nums:
            if len(n) >= 4 and (len(set(n)) == 1 or len(n) > 8):
                issues.append(
                    {
                        "subrule_id": "V8-MED-02",
                        "parent_rule": "FAR-10",
                        "license_value": n,
                        "bbox": list(b.bbox),
                        "reason": "implausible_medical_council_id",
                    }
                )
    return issues[:2]


def _group_rows(boxes: List[TextBox]) -> List[List[TextBox]]:
    sorted_b = sorted(boxes, key=lambda x: (0.5 * (x.bbox[1] + x.bbox[3]), x.bbox[0]))
    rows: List[List[TextBox]] = []
    for b in sorted_b:
        cy = 0.5 * (b.bbox[1] + b.bbox[3])
        if not rows:
            rows.append([b])
            continue
        prev_cy = 0.5 * (rows[-1][0].bbox[1] + rows[-1][0].bbox[3])
        prev_h = max(12, rows[-1][0].bbox[3] - rows[-1][0].bbox[1])
        if abs(cy - prev_cy) <= max(14, prev_h * 0.9):
            rows[-1].append(b)
        else:
            rows.append([b])
    return rows


def audit_duplicate_drug_billing(boxes: List[TextBox]) -> List[Dict[str, Any]]:
    """V8-MED-06 (CRS-09): Price-independent duplicate active drug line-item detector.

    Detects when the same active drug name (e.g. `APIXABAN`, `OMEPRAZOLE`) appears on two
    separate drug rows on the same pharmacy receipt, without relying on prices.
    """
    if len(boxes) < 4:
        return []

    full_txt = " ".join((x.text_norm or x.text_raw or "") for x in boxes)
    if not _is_pharmacy_receipt(full_txt):
        return []

    rows = _group_rows(boxes)
    seen: Dict[str, Tuple[int, float, List[int]]] = {}
    issues: List[Dict[str, Any]] = []

    for r_idx, row in enumerate(rows):
        row_txt = _to_ascii_digits(" ".join((x.text_norm or x.text_raw or "") for x in row))
        # Must look like a drug row (contains dosage/form cue OR a known drug token >= 6 alpha chars)
        has_form = bool(
            re.search(r"\b(?:TAB[A-Z]{0,4}|TEBLT|CAP[A-Z]{0,4}|MG|ML|MCG|VIAL|SYR|AMP|PEARL|DROP|CREAM|GEL|5M|10M)\b", row_txt, re.I)
        )
        # Extract primary active drug token (>= 6 letters, not a generic stopword)
        alpha_tokens = re.findall(r"\b[A-Za-z]{6,}\b", row_txt.upper())
        drug_tok = next((t for t in alpha_tokens if t not in _NON_DRUG_WORDS), None)
        if not drug_tok:
            continue
        if not has_form and len(drug_tok) < 7:
            continue

        rx0 = min(x.bbox[0] for x in row)
        ry0 = min(x.bbox[1] for x in row)
        rx1 = max(x.bbox[2] for x in row)
        ry1 = max(x.bbox[3] for x in row)
        rcy = 0.5 * (ry0 + ry1)
        rh = max(14.0, float(ry1 - ry0))

        matched_key = None
        if drug_tok in seen:
            matched_key = drug_tok
        elif len(drug_tok) >= 7:
            for prev_k in seen:
                if len(prev_k) >= 7 and prev_k[:4] == drug_tok[:4] and abs(len(prev_k) - len(drug_tok)) <= 2:
                    # Lightweight edit distance <= 2 for thermal OCR tolerance
                    diffs = sum(1 for a, b in zip(prev_k, drug_tok) if a != b) + abs(len(prev_k) - len(drug_tok))
                    if diffs <= 2:
                        matched_key = prev_k
                        break
        if matched_key is not None:
            first_row, first_cy, first_bbox = seen[matched_key]
            # Must be a distinct vertical row (not wrapped dosage text of the same line)
            if abs(rcy - first_cy) >= max(24.0, rh * 1.4):
                issues.append(
                    {
                        "subrule_id": "V8-MED-06",
                        "parent_rule": "CRS-09",
                        "drug_name": drug_tok,
                        "first_row": first_row + 1,
                        "duplicate_row": r_idx + 1,
                        "bbox": [rx0, ry0, rx1, ry1],
                        "first_bbox": first_bbox,
                    }
                )
        else:
            seen[drug_tok] = (r_idx, rcy, [rx0, ry0, rx1, ry1])
    return issues[:3]


def audit_therapeutic_duplication_siu(boxes: List[TextBox]) -> List[Dict[str, Any]]:
    """V8-MED-10 (CRS-09): SIU same-class therapeutic duplication detector (non-pricing).

    Flags when >= 2 distinct active drugs from the same clinical pharmacological class
    (e.g. dual SSRI Fluoxetine + Escitalopram, dual PPI, dual Statin, dual DOAC) appear
    on a single pharmacy receipt.
    """
    if len(boxes) < 4:
        return []
    full_upper = " ".join((x.text_norm or x.text_raw or "") for x in boxes).upper()
    if not _is_pharmacy_receipt(full_upper):
        return []

    issues: List[Dict[str, Any]] = []
    for cls_name, members in _THERAPEUTIC_CLASSES.items():
        matched_drugs: Dict[str, List[int]] = {}
        for b in boxes:
            tu = (b.text_norm or b.text_raw or "").upper()
            for drug in members:
                # Match full drug name or reliable 7-char stem for OCR tolerance (e.g. ESOMEPRAZOL)
                stem = drug[:8] if len(drug) >= 9 else drug
                if drug in tu or (len(stem) >= 7 and stem in tu):
                    if drug not in matched_drugs:
                        matched_drugs[drug] = list(b.bbox)
        if len(matched_drugs) >= 2:
            drugs_list = sorted(matched_drugs.keys())
            bboxes = list(matched_drugs.values())
            union_bb = [
                min(bb[0] for bb in bboxes),
                min(bb[1] for bb in bboxes),
                max(bb[2] for bb in bboxes),
                max(bb[3] for bb in bboxes),
            ]
            issues.append(
                {
                    "subrule_id": "V8-MED-10",
                    "parent_rule": "CRS-09",
                    "therapeutic_class": cls_name,
                    "drugs": drugs_list,
                    "bbox": union_bb,
                }
            )
    return issues[:2]


def audit_identity_completeness_and_cropping(pctx: PageContext) -> List[Dict[str, Any]]:
    """V8-MED-09 (CRS-08): Strategic Header Cropping, Blank Patient Name & Anonymous Receipt Detector.

    Catches classic third-party receipt submission & identity-stripping patterns:
    1. Strategic top-edge cropping of a pharmacy receipt header (dense text ink in top 4% strip).
    2. Blank `نام بیمار:` field (label printed, empty space beside it).
    3. Anonymous pharmacy receipt lacking any valid 10-digit National ID and missing barcode/identity.
    """
    if pctx.failed or pctx.gray is None:
        return []
    boxes = list(pctx.pdf_text_boxes or []) + list(pctx.ocr_text_boxes or [])
    if len(boxes) < 6:
        return []

    full_txt = " ".join((b.text_norm or b.text_raw or "") for b in boxes)
    if not _is_pharmacy_receipt(full_txt):
        return []

    h, w = pctx.gray.shape[:2]
    if h < 150 or w < 150:
        return []

    issues: List[Dict[str, Any]] = []

    # 1. Check valid 10-digit Iranian National ID anywhere on receipt (excluding 09.. mobile & 0000.. doctor IDs)
    ascii_full = _to_ascii_digits(full_txt)
    valid_nids: List[str] = []
    for m in _TEN_DIGIT_RE.finditer(ascii_full):
        cand = m.group(1)
        if cand.startswith("09") or cand.startswith("0000"):
            continue
        ok, _, _ = validate_iranian_national_id(cand)
        if ok:
            valid_nids.append(cand)

    # 2. Check blank patient name label (when Persian OCR is available)
    rows = _group_rows(boxes)
    for row in rows:
        r_txt = " ".join((b.text_norm or b.text_raw or "") for b in row)
        if _PATIENT_NAME_LABEL_RE.search(r_txt):
            cleaned = _PATIENT_NAME_LABEL_RE.sub("", r_txt)
            cleaned = re.sub(r"[:\-\.\s\d]+", "", cleaned)
            if len(cleaned) < 2:
                rx0 = min(b.bbox[0] for b in row)
                ry0 = min(b.bbox[1] for b in row)
                rx1 = max(b.bbox[2] for b in row)
                ry1 = max(b.bbox[3] for b in row)
                issues.append(
                    {
                        "subrule_id": "V8-MED-09",
                        "parent_rule": "CRS-08",
                        "anomaly_kind": "blank_patient_name_field",
                        "bbox": [max(0, rx0 - 60), ry0, rx1, ry1],
                    }
                )
                break

    # 3. Strategic top-edge cropping check (dense dark ink right at top 4% strip)
    top_h = max(8, int(h * 0.04))
    top_strip = pctx.gray[:top_h, int(w * 0.08) : int(w * 0.92)]
    top4_ink = float(np.mean(top_strip < 110))
    if top4_ink >= 0.055:
        issues.append(
            {
                "subrule_id": "V8-MED-09",
                "parent_rule": "CRS-08",
                "anomaly_kind": "strategic_header_crop",
                "top4_ink_ratio": round(top4_ink, 4),
                "has_valid_national_id": bool(valid_nids),
                "bbox": [0, 0, w, min(h, int(h * 0.14))],
            }
        )

    # 4. Anonymous / identity-stripped pharmacy receipt (no valid 10-digit NID AND no stamp/barcode or free-uninsured)
    if not valid_nids and not issues:
        # Check if a blue/red stamp overlaps the upper identity zone (like 6.jpg where stamp covers NID)
        has_upper_stamp = False
        if pctx.native_rgb is not None:
            hsv = cv2.cvtColor(pctx.native_rgb[int(h * 0.18) : int(h * 0.31), :], cv2.COLOR_RGB2HSV)
            sat_frac = float(np.mean((hsv[:, :, 1] >= 65) & (hsv[:, :, 2] <= 215)))
            has_upper_stamp = sat_frac >= 0.036
        if not has_upper_stamp:
            issues.append(
                {
                    "subrule_id": "V8-MED-09",
                    "parent_rule": "CRS-08",
                    "anomaly_kind": "anonymous_receipt_missing_identity",
                    "has_valid_national_id": False,
                    "bbox": [0, 0, w, min(h, int(h * 0.25))],
                }
            )

    return issues[:2]


def audit_cross_page_date_chronology(ctx: JobContext) -> List[Dict[str, Any]]:
    """V8-MED-08 (CRS-12): Cross-page & multi-calendar (Jalali / Gregorian / 2-digit year) chronology audit.

    - Converts Gregorian dates (20xx/mm/dd) to Jalali so valid pairs (e.g. 2026/03/18 == 1404/12/27) pass cleanly.
    - Flags obsolete 2-digit year dates (e.g. `16-02-21` = 2016) co-occurring with modern Jalali dates (`1404.05.17`).
    - Flags cross-page Jalali date spreads exceeding 400 days across pages of the same claim PDF.
    """
    valid_pages = [p for p in ctx.pages if not p.failed]
    if not valid_pages:
        return []

    jalali_dates: List[Tuple[int, str, int, List[int]]] = []
    short_year_dates: List[Tuple[int, str, int, List[int]]] = []

    j_re = re.compile(r"(?<!\d)(1[34]\d{2})[/\.\-](\d{1,2})[/\.\-](\d{1,2})(?!\d)")
    g_re = re.compile(r"(?<!\d)(20[12]\d)[/\.\-](\d{1,2})[/\.\-](\d{1,2})(?!\d)")
    s_re = re.compile(r"(?<!\d)(1[0-9]|2[0-9])-(\d{2})-(\d{2})(?!\d)")

    for p in valid_pages:
        boxes = list(p.pdf_text_boxes or []) + list(p.ocr_text_boxes or [])
        for b in boxes:
            txt = _to_ascii_digits(b.text_norm or b.text_raw or "")
            for m in j_re.finditer(txt):
                y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
                ov = _jalali_ord(y, mo, da)
                if ov is not None:
                    jalali_dates.append((p.page_number, f"{y:04d}/{mo:02d}/{da:02d}", ov, list(b.bbox)))
            for m in g_re.finditer(txt):
                gy, gm, gd = int(m.group(1)), int(m.group(2)), int(m.group(3))
                if 1 <= gm <= 12 and 1 <= gd <= 31:
                    jy, jm, jd = gregorian_to_jalali(gy, gm, gd)
                    ov = _jalali_ord(jy, jm, jd)
                    if ov is not None:
                        jalali_dates.append((p.page_number, f"{jy:04d}/{jm:02d}/{jd:02d} (G:{gy}/{gm:02d}/{gd:02d})", ov, list(b.bbox)))
            for m in s_re.finditer(txt):
                sy, sm, sd = int(m.group(1)), int(m.group(2)), int(m.group(3))
                if 1 <= sm <= 12 and 1 <= sd <= 31:
                    short_year_dates.append((p.page_number, m.group(0), 2000 + sy, list(b.bbox)))

    issues: List[Dict[str, Any]] = []
    # 1. Obsolete 2-digit Gregorian year (e.g. 16-02-21 -> 2016) conflicting with Jalali 140x (2021-2029)
    if jalali_dates and short_year_dates:
        ref_p, ref_str, ref_ord, _ = jalali_dates[0]
        ref_jyear = ref_ord // 365
        expected_gyear = ref_jyear + 621
        for sp, sstr, sgy, sbb in short_year_dates:
            if abs(expected_gyear - sgy) >= 3:
                issues.append(
                    {
                        "subrule_id": "V8-MED-08",
                        "parent_rule": "CRS-12",
                        "anomaly_kind": "multi_calendar_year_mismatch",
                        "page": sp,
                        "anomalous_date": sstr,
                        "reference_date": ref_str,
                        "reference_page": ref_p,
                        "year_gap": abs(expected_gyear - sgy),
                        "bbox": sbb,
                    }
                )
                return issues

    # 2. Cross-page Jalali date spread > 400 days across pages of the same claim PDF
    if len(jalali_dates) >= 2:
        min_d = min(jalali_dates, key=lambda x: x[2])
        max_d = max(jalali_dates, key=lambda x: x[2])
        if min_d[0] != max_d[0] and (max_d[2] - min_d[2]) > 400:
            issues.append(
                {
                    "subrule_id": "V8-MED-08",
                    "parent_rule": "CRS-12",
                    "anomaly_kind": "cross_page_date_spread",
                    "page": min_d[0],
                    "earlier_date": min_d[1],
                    "later_date": max_d[1],
                    "later_page": max_d[0],
                    "diff_days": max_d[2] - min_d[2],
                    "bbox": min_d[3],
                }
            )
    return issues


def audit_barcode_vs_printed_tracking(
    boxes: List[TextBox],
    decoded_barcodes: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """V8-BAR-01 / V8-BAR-02: Cross-check decoded 1D barcode / QR numeric payload against printed tracking/serial."""
    if not decoded_barcodes or not boxes:
        return []

    printed_ids: List[Tuple[str, List[int]]] = []
    for idx, b in enumerate(boxes):
        txt = b.text_norm or b.text_raw or ""
        if not _TRACKING_LABEL_RE.search(txt):
            continue
        bx0, by0, bx1, by1 = b.bbox
        bcy = 0.5 * (by0 + by1)
        bh = max(10, by1 - by0)
        line_parts = [txt]
        for j, nb in enumerate(boxes):
            if j == idx:
                continue
            ncy = 0.5 * (nb.bbox[1] + nb.bbox[3])
            if abs(ncy - bcy) <= bh * 1.4:
                line_parts.append(nb.text_norm or nb.text_raw or "")
        ascii_line = _to_ascii_digits(" ".join(line_parts))
        for tok in re.findall(r"\b\d{5,14}\b", ascii_line):
            printed_ids.append((tok, list(b.bbox)))

    if not printed_ids:
        return []

    printed_set = {p[0] for p in printed_ids}
    issues: List[Dict[str, Any]] = []
    for bc in decoded_barcodes:
        payload = _to_ascii_digits(str(bc.get("data") or bc.get("payload") or "").strip())
        if not payload:
            continue
        bc_nums = re.findall(r"\d{5,14}", payload)
        if not bc_nums:
            continue
        matched = any(p in payload or any(p == bn for bn in bc_nums) for p in printed_set)
        if not matched:
            same_len = [p for p in printed_ids if any(len(p[0]) == len(bn) for bn in bc_nums)]
            if same_len:
                sub_id = "V8-BAR-02" if "qr" in str(bc.get("format", "")).lower() else "V8-BAR-01"
                issues.append(
                    {
                        "subrule_id": sub_id,
                        "parent_rule": "BAR-02" if sub_id == "V8-BAR-02" else "BAR-01",
                        "barcode_payload": bc_nums[0],
                        "printed_id": same_len[0][0],
                        "bbox": same_len[0][1],
                    }
                )
    return issues[:2]


def audit_cross_page_patient_identity(ctx: JobContext) -> List[Dict[str, Any]]:
    """V8-MED-07 (CRS-05): Check that valid Iranian National IDs stay consistent across pages of a claim PDF."""
    valid_pages = [p for p in ctx.pages if not p.failed]
    if len(valid_pages) < 2:
        return []

    page_nids: List[Tuple[int, str, List[int]]] = []
    for p in valid_pages:
        boxes = p.pdf_text_boxes or p.ocr_text_boxes
        for idx, b in enumerate(boxes):
            txt = b.text_norm or b.text_raw or ""
            if not _NID_LABEL_RE.search(txt):
                continue
            bx0, by0, bx1, by1 = b.bbox
            bcy = 0.5 * (by0 + by1)
            bh = max(10, by1 - by0)
            parts = [txt]
            for j, nb in enumerate(boxes):
                if j == idx:
                    continue
                ncy = 0.5 * (nb.bbox[1] + nb.bbox[3])
                if abs(ncy - bcy) <= bh * 1.4:
                    parts.append(nb.text_norm or nb.text_raw or "")
            ascii_line = _to_ascii_digits(" ".join(parts))
            for m in _TEN_DIGIT_RE.finditer(ascii_line):
                cand = m.group(1)
                if cand.startswith("09"):
                    continue
                ok, _, _ = validate_iranian_national_id(cand)
                if ok:
                    page_nids.append((p.page_number, cand, list(b.bbox)))
                    break

    distinct_nids = {nid for _, nid, _ in page_nids}
    if len(distinct_nids) >= 2:
        first_p, first_nid, _ = page_nids[0]
        for pnum, nid, bbox in page_nids[1:]:
            if nid != first_nid:
                return [
                    {
                        "subrule_id": "V8-MED-07",
                        "parent_rule": "CRS-05",
                        "page": pnum,
                        "expected_national_id": first_nid,
                        "conflicting_national_id": nid,
                        "first_page": first_p,
                        "bbox": bbox,
                    }
                ]
    return []
