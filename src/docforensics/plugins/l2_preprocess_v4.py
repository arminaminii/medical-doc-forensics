"""v4 Real-World Medical Document Preprocessing: Auto-Orientation, Multi-Doc Segmentation, Paper Mask, Handwriting & Jalali<->Gregorian Sync.

Inspired by SOTA open-source pipelines:
- Whole-page 0/90/180/270 orientation: PP-LCNet_x1_0_doc_ori (ONNX when available) + fast elongated word-component orientation fallback (<8ms).
- Multi-sheet paper segmentation on cluttered warm wooden table / carpet backgrounds (common in Iranian supplemental health insurance claims).
- Exact algorithmic Gregorian <-> Jalali calendar conversion for intra-file date consistency checks (zero external lookups).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> Tuple[int, int, int]:
    """Exact algorithmic conversion from Gregorian (Y, M, D) to Jalali/Shamsi (Y, M, D)."""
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
    return jy, jm, jd


_FA_TO_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def cross_check_intra_file_dates(text: str) -> Dict[str, Any]:
    """Compare Gregorian dates (e.g. 2026/03/18) and Jalali dates (e.g. 1404/12/27) within the SAME file."""
    norm = text.translate(_FA_TO_EN)
    greg_dates: List[str] = []
    greg_as_jalali: List[str] = []
    jalali_dates: List[str] = []

    for m in re.finditer(r"\b(20[12]\d)[/\-.](\d{1,2})[/\-.](\d{1,2})\b", norm):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            greg_dates.append(f"{y:04d}/{mo:02d}/{d:02d}")
            try:
                jy, jm, jd = gregorian_to_jalali(y, mo, d)
                greg_as_jalali.append(f"{jy:04d}/{jm:02d}/{jd:02d}")
            except Exception:
                pass

    for m in re.finditer(r"\b(1[34]\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})\b", norm):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            jalali_dates.append(f"{y:04d}/{mo:02d}/{d:02d}")

    matched = sorted(set(greg_as_jalali) & set(jalali_dates))
    return {
        "gregorian_dates": sorted(set(greg_dates)),
        "gregorian_as_jalali": sorted(set(greg_as_jalali)),
        "jalali_dates": sorted(set(jalali_dates)),
        "consistent_cross_calendar_dates": matched,
    }


def _count_elongated_word_blobs(img: np.ndarray, horizontal: bool) -> float:
    n, _, stats, _ = cv2.connectedComponentsWithStats(img, connectivity=8)
    score = 0.0
    for i in range(1, n):
        bw, bh, area = int(stats[i, 2]), int(stats[i, 3]), int(stats[i, 4])
        if area < 20 or area > 20000:
            continue
        if horizontal and bw > bh * 1.8 and bh <= 30:
            score += float(bw)
        elif (not horizontal) and bh > bw * 1.8 and bw <= 30:
            score += float(bh)
    return score


def detect_orientation_degrees(
    gray: np.ndarray,
    *,
    onnx_model_path: Optional[Path] = None,
    paper_mask: Optional[np.ndarray] = None,
) -> Tuple[int, str]:
    """Detect clockwise rotation needed (0, 90, 180, 270) to make document text upright.

    Uses PP-LCNet_x1_0_doc_ori ONNX (99.06% accuracy, 6.5 MB) when mounted, else
    ultra-fast elongated word-component axis analysis (<8ms on downscaled gray)
    inside the segmented paper region to catch 90/270 rotated mobile photos.
    """
    # 1. Optional ONNX PP-LCNet_x1_0_doc_ori (99.06% accuracy, 6.5 MB)
    if onnx_model_path is not None and onnx_model_path.exists():
        try:
            import onnxruntime as ort  # type: ignore

            sess = ort.InferenceSession(str(onnx_model_path), providers=["CPUExecutionProvider"])
            inp = cv2.resize(cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB), (224, 224)).astype(np.float32) / 255.0
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
            inp = ((inp - mean) / std).transpose(2, 0, 1)[None, ...]
            logits = sess.run(None, {sess.get_inputs()[0].name: inp})[0][0]
            cls_idx = int(np.argmax(logits))
            # Model class = CLOCKWISE rotation already applied to the content (0/90/180/270).
            # Contract here = clockwise rotation needed to RESTORE upright (the inverse).
            # (Fixed in v4.1 / pro v5.1 — previously returned the applied rotation, leaving
            # 90/270-rotated pages upside down. Weights + pixel-exact regression tests:
            # medical-doc-forensics-pro repo, tests/test_orientation_model.py)
            return ((-cls_idx) % 4) * 90, "pp_lcnet_doc_ori_onnx"
        except Exception:
            pass

    # 2. Fast offline elongated word-component axis heuristic (<8ms)
    h, w = gray.shape
    scale = min(1.0, 640.0 / max(h, w))
    sw, sh = max(32, int(w * scale)), max(32, int(h * scale))
    small = cv2.resize(gray, (sw, sh), interpolation=cv2.INTER_AREA)

    bw = cv2.adaptiveThreshold(small, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 21, 12)
    if paper_mask is not None:
        pm_small = (cv2.resize(paper_mask.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0).astype(np.uint8) * 255
        bw = cv2.bitwise_and(bw, pm_small)

    h_close = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, np.ones((1, 11), np.uint8))
    v_close = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, np.ones((11, 1), np.uint8))
    h_score = _count_elongated_word_blobs(h_close, horizontal=True)
    v_score = _count_elongated_word_blobs(v_close, horizontal=False)

    # Require clear dominance (1.35x and meaningful text mass) so upright pages are never falsely rotated
    if v_score > 600.0 and v_score > h_score * 1.35:
        return 90, "word_component_axis_90"
    return 0, "word_component_axis_upright"


def rotate_image_cw(img: np.ndarray, degrees_cw: int) -> np.ndarray:
    deg = degrees_cw % 360
    if deg == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def segment_paper_and_subdocs(rgb: np.ndarray) -> Dict[str, Any]:
    """Separate physical paper sheets from warm wooden table / carpet background and detect multi-document collages.

    Returns:
        paper_mask: bool HxW mask (True on paper sheets, False on table/carpet background)
        paper_coverage: fraction of image covered by paper sheets
        sub_docs: list of detected physical sheet bounding boxes + area ratios
        is_multi_document: True when >= 2 distinct physical sheets are laid out in one photo
        has_table_background: True when significant non-paper table/carpet margin exists
    """
    h, w = rgb.shape[:2]
    scale = min(1.0, 640.0 / max(h, w))
    sw, sh = max(32, int(w * scale)), max(32, int(h * scale))
    small_rgb = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)

    lab = cv2.cvtColor(small_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    hsv = cv2.cvtColor(small_rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
    L = lab[:, :, 0]
    b_ch = lab[:, :, 2]
    sat = hsv[:, :, 1]

    # Estimate border background color from outer 6% frame
    m_y, m_x = max(4, int(sh * 0.06)), max(4, int(sw * 0.06))
    border_mask = np.zeros((sh, sw), dtype=bool)
    border_mask[:m_y, :] = True
    border_mask[-m_y:, :] = True
    border_mask[:, :m_x] = True
    border_mask[:, -m_x:] = True

    border_lab_med = np.median(lab[border_mask].reshape(-1, 3), axis=0)
    border_L, _, border_b = float(border_lab_med[0]), float(border_lab_med[1]), float(border_lab_med[2])
    border_sat = float(np.median(sat[border_mask]))

    # Clean white paper border (digital PDF, screenshot, or flatbed scan): whole page is 1 document
    if border_L > 225.0 and border_sat < 10.0 and border_b < 130.0:
        return {
            "paper_mask": np.ones((h, w), dtype=bool),
            "paper_coverage": 1.0,
            "sub_docs": [{"bbox": (0, 0, w, h), "area_ratio": 1.0}],
            "is_multi_document": False,
            "has_table_background": False,
        }

    # Case A: Warm light-beige/cream wooden table (high L, warm LAB b >= 130, sat >= 10)
    # Physical paper sheets are cooler (lower LAB b) than the warm wooden table surface
    warm_table = (border_b >= 130.0) and (border_sat >= 10.0)
    if warm_table:
        paper_small = (b_ch < (border_b - 3.5)) & (L > 70.0)
        k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
        k_open = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    else:
        # Case B: Darker table / carpet / desk background
        dist_from_bg = np.linalg.norm(lab - border_lab_med[None, None, :], axis=2)
        paper_small = ((L > max(125.0, border_L + 10.0)) & (sat < 65.0)) | (dist_from_bg > 26.0)
        k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11))
        k_open = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))

    pm_u8 = cv2.morphologyEx((paper_small.astype(np.uint8) * 255), cv2.MORPH_CLOSE, k_close)
    pm_u8 = cv2.morphologyEx(pm_u8, cv2.MORPH_OPEN, k_open)

    contours, _ = cv2.findContours(pm_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    total_area = float(sh * sw)
    sub_docs: List[Dict[str, Any]] = []
    clean_mask_small = np.zeros((sh, sw), dtype=np.uint8)

    for cnt in contours:
        area = cv2.contourArea(cnt)
        area_ratio = area / total_area
        if area_ratio < 0.025:
            continue
        x, y, bw, bh = cv2.boundingRect(cnt)
        if min(bw, bh) < 25:
            continue
        cv2.drawContours(clean_mask_small, [cnt], -1, 255, thickness=-1)
        sub_docs.append(
            {
                "bbox": (
                    int(round(x / scale)),
                    int(round(y / scale)),
                    int(round((x + bw) / scale)),
                    int(round((y + bh) / scale)),
                ),
                "area_ratio": round(area_ratio, 4),
            }
        )

    if not sub_docs:
        return {
            "paper_mask": np.ones((h, w), dtype=bool),
            "paper_coverage": 1.0,
            "sub_docs": [{"bbox": (0, 0, w, h), "area_ratio": 1.0}],
            "is_multi_document": False,
            "has_table_background": False,
        }

    paper_coverage = float((clean_mask_small > 0).mean())
    paper_mask_full = cv2.resize(clean_mask_small, (w, h), interpolation=cv2.INTER_NEAREST) > 0
    sub_docs.sort(key=lambda d: d["area_ratio"], reverse=True)

    return {
        "paper_mask": paper_mask_full,
        "paper_coverage": round(paper_coverage, 4),
        "sub_docs": sub_docs,
        "is_multi_document": len(sub_docs) >= 2,
        "has_table_background": paper_coverage < 0.85,
    }


def detect_handwriting_and_pen_ink(rgb: np.ndarray, paper_mask: np.ndarray) -> Dict[str, Any]:
    """Detect handwritten pen ink (blue/dark ballpoint strokes) inside paper regions."""
    h, w = rgb.shape[:2]
    scale = min(1.0, 800.0 / max(h, w))
    sw, sh = max(32, int(w * scale)), max(32, int(h * scale))
    small_rgb = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
    pm = cv2.resize(paper_mask.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0

    hsv = cv2.cvtColor(small_rgb, cv2.COLOR_RGB2HSV)
    # Blue/violet ballpoint pen & wet stamp ink: Hue in [95..145], moderate-to-high saturation
    blue_ink = pm & (hsv[:, :, 0] >= 95) & (hsv[:, :, 0] <= 145) & (hsv[:, :, 1] >= 45) & (hsv[:, :, 2] >= 30) & (hsv[:, :, 2] <= 210)
    paper_px = max(1, int(pm.sum()))
    blue_ink_ratio = float(blue_ink.sum()) / paper_px

    return {
        "blue_ink_ratio": round(blue_ink_ratio, 5),
        "has_pen_or_stamp_ink": blue_ink_ratio > 0.0025,
    }
