"""v6 Multi-Scale Non-OCR Visual Forensics Engine.

Detects localized digital text replacement, neutral-gray pasting onto color-scanned
receipts/documents, and sharp local ink-chroma/background-flatness drops strictly
from pixel physics — 100% independent of OCR accuracy or language packs.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

import cv2
import numpy as np


def detect_non_ocr_digital_paste_anomalies(rgb: np.ndarray) -> List[Dict[str, Any]]:
    """Scan ink-bearing field patches at fine multi-scale resolution for localized
    neutral-gray digital paste / white-out text replacement on color-captured documents.

    Physical basis:
    - Real color-scanned or camera-photographed paper (even black-and-white thermal
      receipts) exhibits slight sensor/scanner RGB chromaticity on ink edges (chroma ~ 1.3..4.0).
    - Digitally erasing a field with pure white (255,255,255) and typing digital black
      text (R=G=B) causes a sharp localized drop in ink chromaticity relative to immediate
      vertical/horizontal peer text lines on the exact same page.
    """
    h, w = rgb.shape[:2]
    if h < 120 or w < 120:
        return []

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    chroma = np.max(rgb, axis=2).astype(np.float32) - np.min(rgb, axis=2).astype(np.float32)

    # Exclude high-saturation wet stamps & ballpoint pen strokes so they don't distort peer stats
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    stamp_mask = hsv[:, :, 1] >= 45
    stamp_zone = cv2.dilate(stamp_mask.astype(np.uint8), np.ones((21, 21), np.uint8)) > 0

    ink_mask = (gray < 175) & (~stamp_mask)
    if int(ink_mask.sum()) < 200:
        return []

    # Check global ink chromaticity: skip true 1-bit/pure-grayscale scans (med < 1.2)
    global_ink_chroma = float(np.median(chroma[ink_mask]))
    if global_ink_chroma < 1.20:
        return []

    # Build ink-only chroma sums via fast vectorized cv2.boxFilter
    ink_f = ink_mask.astype(np.float32)
    ink_chroma_img = chroma * ink_f

    # Fine field-sized window (adapts cleanly from 302px narrow receipts to 1600px A4 scans)
    bw = max(36, min(140, int(round(w * 0.18))))
    bh = max(14, min(40, int(round(h * 0.022))))
    ow, oh = min(w - 2, bw * 3), min(h - 2, bh * 5)

    in_cnt = cv2.boxFilter(ink_f, -1, (bw, bh), normalize=False, borderType=cv2.BORDER_CONSTANT)
    in_sum = cv2.boxFilter(ink_chroma_img, -1, (bw, bh), normalize=False, borderType=cv2.BORDER_CONSTANT)
    out_cnt = cv2.boxFilter(ink_f, -1, (ow, oh), normalize=False, borderType=cv2.BORDER_CONSTANT)
    out_sum = cv2.boxFilter(ink_chroma_img, -1, (ow, oh), normalize=False, borderType=cv2.BORDER_CONSTANT)

    ring_cnt = np.maximum(0.0, out_cnt - in_cnt)
    ring_sum = np.maximum(0.0, out_sum - in_sum)

    in_mean = np.divide(in_sum, np.maximum(1.0, in_cnt))
    ring_mean = np.divide(ring_sum, np.maximum(1.0, ring_cnt))

    # Avoid outer margins (top 12% headers/barcodes, bottom 10% clipped borders, 4% side margins)
    my_top, my_bot = int(h * 0.14), int(h * 0.88)
    mx = int(w * 0.05)
    min_ink_px = max(35.0, float(bw * bh) * 0.06)
    min_ring_px = max(180.0, float(bw * bh) * 0.35)

    valid = np.zeros((h, w), dtype=bool)
    valid[my_top:my_bot, mx : w - mx] = True
    valid &= (in_cnt >= min_ink_px) & (ring_cnt >= min_ring_px) & (~stamp_zone)

    ratio = (in_mean + 0.05) / (ring_mean + 0.05)
    # Sharp localized drop to near-neutral digital gray ink surrounded by color-scanned ink
    hit_mask = valid & (ring_mean >= 1.60) & (in_mean <= 0.18) & (ratio <= 0.12)
    if not np.any(hit_mask):
        return []

    # Group contiguous hit pixels and pick strongest distinct non-overlapping field candidates
    hit_u8 = hit_mask.astype(np.uint8) * 255
    hit_u8 = cv2.dilate(hit_u8, np.ones((bh, bw // 2), np.uint8), iterations=1)
    num_l, labels, stats, _ = cv2.connectedComponentsWithStats(hit_u8, connectivity=8)

    anomalies: List[Dict[str, Any]] = []
    for i in range(1, num_l):
        comp_mask = hit_mask & (labels == i)
        if not np.any(comp_mask):
            continue
        # Peak point with lowest chroma ratio inside this cluster
        best_idx = int(np.argmin(np.where(comp_mask, ratio, 99.0)))
        cy, cx = np.unravel_index(best_idx, ratio.shape)
        x0 = max(0, int(cx - bw // 2))
        y0 = max(0, int(cy - bh // 2))
        x1 = min(w, int(cx + bw // 2))
        y1 = min(h, int(cy + bh // 2))

        in_val = float(in_mean[cy, cx])
        ring_val = float(ring_mean[cy, cx])
        rat_val = float(ratio[cy, cx])

        # Expand slightly vertically if adjacent line right below/above also shows low chroma (< 1.25)
        if y1 + bh < my_bot:
            below_ink = ink_mask[y1 : y1 + bh, x0:x1]
            if int(below_ink.sum()) >= 20 and float(chroma[y1 : y1 + bh, x0:x1][below_ink].mean()) <= 1.25:
                y1 = min(h, y1 + bh)

        anomalies.append(
            {
                "rule_id": "COL-05",
                "bbox": (x0, y0, x1, y1),
                "ink_chroma": round(in_val, 3),
                "neighbor_ink_chroma": round(ring_val, 3),
                "chroma_ratio": round(rat_val, 3),
                "score": round(1.0 - rat_val, 3),
            }
        )

    anomalies.sort(key=lambda d: d["chroma_ratio"])
    return anomalies[:3]
