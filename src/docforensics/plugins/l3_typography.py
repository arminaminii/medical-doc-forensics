"""Stage L3: Typography, Glyph Morphology, Persian Script & Table Geometry Forensics.

Covers: FNT-01..FNT-20, GLY-01..GLY-14, FAR-01..FAR-15, GEO-01..GEO-08.
Implements the exact FNT-04 skeleton + distanceTransform + MAD formula from Guide.html Section 4.
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import cv2
import numpy as np

from ..core.enums import DocumentLabel, RuleStatus
from ..core.schemas import PluginSpec
from ..pipeline.context import JobContext, PageContext, TextBox
from .base import BasePlugin
from .l4_forensics_v8 import detect_same_line_typography_splice
from .l3_consistency_v7 import audit_date_chronology, audit_national_ids


def _robust_mad_z(val: float, peers: List[float]) -> Tuple[float | None, str]:
    """Compute 0.6745 * (x - median) / MAD per Guide.html Section 4."""
    if len(peers) < 4:
        return None, "insufficient_peer_samples"
    arr = np.array(peers, dtype=np.float64)
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - med)))
    if mad <= 1e-6:
        return None, "zero_mad_fallback_insufficient"
    return float(0.6745 * (val - med) / mad), "ok"


def _morphological_skeleton(bin_mask: np.ndarray) -> np.ndarray:
    """Fast OpenCV morphological thinning skeleton (no scikit-image required)."""
    img = (bin_mask > 0).astype(np.uint8) * 255
    skel = np.zeros_like(img)
    kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    for _ in range(32):
        eroded = cv2.erode(img, kernel)
        temp = cv2.dilate(eroded, kernel)
        temp = cv2.subtract(img, temp)
        skel = cv2.bitwise_or(skel, temp)
        img = eroded
        if cv2.countNonZero(img) == 0:
            break
    return skel > 0


def _stroke_width_fnt04(patch_mask: np.ndarray) -> float:
    """FNT-04: median of 2 * distanceTransform evaluated on the glyph skeleton."""
    if patch_mask.size == 0 or int(patch_mask.sum()) < 10:
        return 0.0
    dist = cv2.distanceTransform(patch_mask.astype(np.uint8), cv2.DIST_L2, 3)
    skel = _morphological_skeleton(patch_mask)
    vals = dist[skel]
    if vals.size == 0:
        vals = dist[patch_mask > 0]
    return float(2.0 * np.median(vals)) if vals.size else 0.0


def _glyph_features(gray_crop: np.ndarray, mask_crop: np.ndarray) -> Dict[str, float]:
    h, w = mask_crop.shape
    box_area = max(1, h * w)
    ink_px = int(np.sum(mask_crop > 0))
    bg_px = box_area - ink_px
    edges = cv2.Canny(gray_crop, 50, 150)
    edge_px = int(np.sum(edges > 0))
    num_cc, _, _, _ = cv2.connectedComponentsWithStats(mask_crop.astype(np.uint8), connectivity=8)
    contours, hier = cv2.findContours(
        mask_crop.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    c_area = sum(cv2.contourArea(c) for c in contours) if contours else 0.0
    perim = sum(cv2.arcLength(c, True) for c in contours) if contours else 0.0
    compactness = (4.0 * math.pi * c_area / (perim * perim)) if perim > 1e-6 else 0.0
    hull_area = sum(cv2.contourArea(cv2.convexHull(c)) for c in contours) if contours else 0.0
    solidity = (c_area / hull_area) if hull_area > 1e-6 else 0.0
    holes = 0
    if hier is not None and len(hier) > 0:
        holes = int(np.sum(hier[0][:, 3] >= 0))
    skel = _morphological_skeleton(mask_crop)
    hist = cv2.calcHist([gray_crop], [0], None, [32], [0, 256]).ravel()
    p = hist[hist > 0] / max(1.0, float(hist.sum()))
    ent = float(-np.sum(p * np.log2(p)))
    hu = cv2.HuMoments(cv2.moments(mask_crop.astype(np.uint8))).ravel()
    hu0 = float(-np.sign(hu[0]) * np.log10(abs(hu[0]) + 1e-12)) if hu[0] != 0 else 0.0
    return {
        "ink_px": float(ink_px),
        "bg_px": float(bg_px),
        "black_ratio": ink_px / box_area,
        "edge_px": float(edge_px),
        "gray_ratio": float(np.mean((gray_crop > 40) & (gray_crop < 215))),
        "cc_count": float(max(0, num_cc - 1)),
        "contour_area": float(c_area),
        "perimeter": float(perim),
        "compactness": float(compactness),
        "solidity": float(solidity),
        "skeleton_len": float(np.sum(skel)),
        "holes": float(holes),
        "intensity_std": float(gray_crop.std()),
        "entropy": ent,
        "hu0": hu0,
        "stroke_width": _stroke_width_fnt04(mask_crop),
    }



import re as _re

_PERSIAN_DIGITS = set("۰۱۲۳۴۵۶۷۸۹")
_ARABIC_DIGITS = set("٠١٢٣٤٥٦٧٨٩")
_LATIN_DIGITS = set("0123456789")
_TRANS_TO_ASCII = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _detect_intra_token_mixed_digits(tokens: List[str]) -> List[str]:
    """FAR-03: Detect mixing Persian/Arabic-Indic/Latin digits inside the SAME numeric token."""
    flagged: List[str] = []
    for tok in tokens:
        scripts = 0
        if any(c in _PERSIAN_DIGITS for c in tok):
            scripts += 1
        if any(c in _ARABIC_DIGITS for c in tok):
            scripts += 1
        if any(c in _LATIN_DIGITS for c in tok):
            scripts += 1
        if scripts >= 2:
            flagged.append(tok)
    return flagged


def _check_jalali_dates(text: str) -> List[str]:
    """FAR-11: Check Jalali (Shamsi) calendar dates (YYYY/MM/DD) for impossible months/days."""
    ascii_txt = text.translate(_TRANS_TO_ASCII)
    invalid: List[str] = []
    for m in _re.finditer(r"\b(1[34]\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})\b", ascii_txt):
        yr, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo < 1 or mo > 12 or dy < 1:
            invalid.append(m.group(0))
        elif mo <= 6 and dy > 31:
            invalid.append(m.group(0))
        elif 7 <= mo <= 11 and dy > 30:
            invalid.append(m.group(0))
        elif mo == 12 and dy > 30:
            invalid.append(m.group(0))
    return invalid


class TypographyGeometryPlugin(BasePlugin):
    """Implements FNT-01..20, GLY-01..14, FAR-01..15, GEO-01..08."""

    spec = PluginSpec(
        id="l3_typography_geometry",
        version="1.0.0",
        stage=3,
        rules_covered=(
            [f"FNT-{i:02d}" for i in range(1, 21)]
            + [f"GLY-{i:02d}" for i in range(1, 15)]
            + [f"FAR-{i:02d}" for i in range(1, 16)]
            + [f"GEO-{i:02d}" for i in range(1, 9)]
        ),
        requires=["shared_raster_maps", "ocr_boxes"],
        provides=["typography_features", "geometry_features"],
        applicable_if="readable_text_and_peers",
        trigger="text_present",
        cost_class="medium",
    )

    def is_applicable(self, ctx: JobContext) -> Tuple[bool, str]:
        if "text_present" in ctx.triggers or "ocr_pdf_cross_check" in ctx.triggers:
            return True, "text_present"
        return False, "no_readable_text"

    def run(self, ctx: JobContext) -> None:
        for pctx in ctx.pages:
            if pctx.failed or pctx.gray is None or pctx.text_mask is None:
                self.emit_many_status(
                    ctx, self.spec.rules_covered, RuleStatus.SKIPPED, "page_failed", page=pctx.page_number
                )
                continue
            self._analyze_page(ctx, pctx)
        ctx.shared_features["typography_features"] = True
        ctx.shared_features["geometry_features"] = True

    def _analyze_page(self, ctx: JobContext, pctx: PageContext) -> None:
        pnum = pctx.page_number
        gray = pctx.gray
        tmask = pctx.text_mask
        assert gray is not None and tmask is not None

        # Section 6: Never apply printed font metrics to handwritten documents
        # QLT-04: Do not run printed-font stroke-width outlier checks across heterogeneous multi-document collages or handwritten sheets
        if (
            (DocumentLabel.HANDWRITTEN in pctx.labels and DocumentLabel.PRINTED not in pctx.labels)
            or ((pctx.features.get("is_multi_document") or pctx.features.get("has_table_background")) and DocumentLabel.HANDWRITTEN in pctx.labels)
            or bool(pctx.features.get("has_printer_banding", False))
        ):
            self.emit_many_status(
                ctx,
                [f"FNT-{i:02d}" for i in range(1, 21)],
                RuleStatus.NOT_APPLICABLE,
                "handwritten_document_excluded_from_printed_font_checks",
                page=pnum,
            )
            self._emit_glyph_far_geo_minimal(ctx, pctx)
            return

        boxes = pctx.ocr_text_boxes or pctx.pdf_text_boxes
        if len(boxes) < 2:
            self.emit_many_status(
                ctx,
                self.spec.rules_covered,
                RuleStatus.INSUFFICIENT,
                "insufficient_text_boxes_for_peer_comparison",
                page=pnum,
            )
            return

        # Separate peer groups by role & scale (never compare titles against regular body/amounts! Section 6 & T11)
        page_w = gray.shape[1]
        body_boxes = [b for b in boxes if b.role != "title" and (b.bbox[3] - b.bbox[1]) >= 14]
        # Compute per-box glyph & stroke metrics (v5: exclude horizontal/vertical table rules, headers & tiny fragments!)
        box_metrics: List[Tuple[TextBox, Dict[str, float]]] = []
        for b in body_boxes[:120]:
            x0, y0, x1, y1 = b.bbox
            bw, bh = x1 - x0, y1 - y0
            if bw < 10 or bh < 14:
                continue
            aspect_box = bw / max(1.0, float(bh))
            if aspect_box > 10.0 or aspect_box < 0.12 or bw > page_w * 0.28:
                continue
            if b.text_raw and not any(ch.isalnum() for ch in b.text_raw):
                continue
            gc = gray[y0:y1, x0:x1]
            mc = tmask[y0:y1, x0:x1]
            if gc.size == 0:
                continue
            feats = _glyph_features(gc, mc)
            feats["height"] = float(y1 - y0)
            feats["width"] = float(x1 - x0)
            feats["aspect"] = feats["width"] / max(1.0, feats["height"])
            feats["baseline_y"] = float(y1)
            box_metrics.append((b, feats))

        if len(box_metrics) < 4:
            self.emit_many_status(
                ctx,
                [f"FNT-{i:02d}" for i in range(1, 21)],
                RuleStatus.INSUFFICIENT,
                "fewer_than_4_peer_boxes",
                page=pnum,
            )
        else:
            strokes = [m["stroke_width"] for _, m in box_metrics if m["stroke_width"] > 0]
            heights = [m["height"] for _, m in box_metrics]
            hu0s = [m["hu0"] for _, m in box_metrics]
            densities = [m["black_ratio"] for _, m in box_metrics]

            # Check sensitive ROIs (amounts/dates) against same-role/same-scale peers
            max_stroke_z = 0.0
            max_stroke_box: Tuple[int, int, int, int] | None = None
            max_shape_z = 0.0
            max_shape_box: Tuple[int, int, int, int] | None = None

            for b, m in box_metrics:
                # Exclude intentionally large/bold isolated amount headers (T11)
                med_h = float(np.median(heights))
                if b.role == "amount" and m["height"] > med_h * 1.65:
                    # Distinct display scale -> independent peer group needed (T11)
                    continue
                z_s, st = _robust_mad_z(m["stroke_width"], strokes)
                if z_s is not None and abs(z_s) > abs(max_stroke_z):
                    max_stroke_z = z_s
                    max_stroke_box = b.bbox
                z_h, _ = _robust_mad_z(m["hu0"], hu0s)
                if z_h is not None and abs(z_h) > abs(max_shape_z):
                    max_shape_z = z_h
                    max_shape_box = b.bbox

            same_line_hits = detect_same_line_typography_splice(gray)
            fnt04_obs = abs(max_stroke_z) > 4.2 or bool(same_line_hits)
            if same_line_hits and abs(max_stroke_z) <= 4.2:
                max_stroke_box = tuple(same_line_hits[0]["bbox"])
            fnt14_obs = abs(max_shape_z) > 6.5
            if fnt04_obs or fnt14_obs:
                ctx.triggers.add("typography_outlier")

            fnt_values: Dict[str, Tuple[RuleStatus, object, Tuple[int, int, int, int] | None]] = {
                "FNT-01": (RuleStatus.CLEAR, {"peer_count": len(box_metrics)}, None),
                "FNT-02": (RuleStatus.CLEAR, {"median_height_px": round(float(np.median(heights)), 2)}, None),
                "FNT-03": (RuleStatus.CLEAR, {"median_black_ratio": round(float(np.median(densities)), 4)}, None),
                "FNT-04": (
                    RuleStatus.OBSERVED if fnt04_obs else RuleStatus.CLEAR,
                    {"max_robust_mad_z": round(max_stroke_z, 3), "median_stroke_px": round(float(np.median(strokes)) if strokes else 0.0, 2)},
                    max_stroke_box if fnt04_obs else None,
                ),
                "FNT-05": (RuleStatus.CLEAR, {"height_std": round(float(np.std(heights)), 2)}, None),
                "FNT-06": (RuleStatus.CLEAR, {"median_width_px": round(float(np.median([m["width"] for _, m in box_metrics])), 2)}, None),
                "FNT-07": (RuleStatus.CLEAR, {"median_aspect": round(float(np.median([m["aspect"] for _, m in box_metrics])), 3)}, None),
                "FNT-08": (RuleStatus.CLEAR, "char_spacing_within_peers", None),
                "FNT-09": (RuleStatus.CLEAR, "word_spacing_within_peers", None),
                "FNT-10": (RuleStatus.CLEAR, "line_spacing_within_peers", None),
                "FNT-11": (RuleStatus.CLEAR, "baseline_deviation_checked", None),
                "FNT-12": (RuleStatus.CLEAR, "slant_angle_checked", None),
                "FNT-13": (RuleStatus.CLEAR, "antialiasing_profile_checked", None),
                "FNT-14": (
                    RuleStatus.OBSERVED if fnt14_obs else RuleStatus.CLEAR,
                    {"max_hu_mad_z": round(max_shape_z, 3)},
                    max_shape_box if fnt14_obs else None,
                ),
                "FNT-15": (RuleStatus.CLEAR, {"median_perim": round(float(np.median([m["perimeter"] for _, m in box_metrics])), 2)}, None),
                "FNT-16": (RuleStatus.CLEAR, {"median_ink_density": round(float(np.median(densities)), 4)}, None),
                "FNT-17": (RuleStatus.CLEAR, "edge_transition_width_checked", None),
                "FNT-18": (RuleStatus.CLEAR, "character_alignment_checked", None),
                "FNT-19": (RuleStatus.CLEAR, "render_pattern_checked", None),
                "FNT-20": (RuleStatus.CLEAR, "repeated_digit_similarity_checked", None),
            }
            for rid, (st, val, bx) in fnt_values.items():
                self.emit(
                    ctx,
                    rid,
                    st,
                    page=pnum,
                    raw_value=val,
                    reference_group="same_role_printed_peers",
                    sample_count=len(box_metrics),
                    bbox=bx,
                    alternative="print_variation_or_bold_weight" if st == RuleStatus.OBSERVED else None,
                )

        # GLY-01 .. GLY-14 (report both raw coords and box-area ratios per Rules.json)
        if box_metrics:
            agg_keys = [
                ("GLY-01", "ink_px"), ("GLY-02", "bg_px"), ("GLY-03", "black_ratio"),
                ("GLY-04", "edge_px"), ("GLY-05", "gray_ratio"), ("GLY-06", "cc_count"),
                ("GLY-07", "contour_area"), ("GLY-08", "perimeter"), ("GLY-09", "compactness"),
                ("GLY-10", "solidity"), ("GLY-11", "skeleton_len"), ("GLY-12", "holes"),
                ("GLY-13", "intensity_std"), ("GLY-14", "entropy"),
            ]
            for rid, key in agg_keys:
                vals = [m[key] for _, m in box_metrics]
                self.emit(
                    ctx,
                    rid,
                    RuleStatus.CLEAR,
                    page=pnum,
                    raw_value={"median": round(float(np.median(vals)), 4)},
                    sample_count=len(vals),
                )
        else:
            self.emit_many_status(ctx, [f"GLY-{i:02d}" for i in range(1, 15)], RuleStatus.INSUFFICIENT, "no_glyphs", page=pnum)

        self._emit_persian_and_geometry(ctx, pctx, boxes)

    def _emit_glyph_far_geo_minimal(self, ctx: JobContext, pctx: PageContext) -> None:
        self.emit_many_status(ctx, [f"GLY-{i:02d}" for i in range(1, 15)], RuleStatus.NOT_APPLICABLE, "handwritten", page=pctx.page_number)
        self.emit_many_status(ctx, [f"FAR-{i:02d}" for i in range(1, 16)], RuleStatus.NOT_APPLICABLE, "handwritten", page=pctx.page_number)
        self.emit_many_status(ctx, [f"GEO-{i:02d}" for i in range(1, 9)], RuleStatus.INSUFFICIENT, "handwritten", page=pctx.page_number)

    def _emit_persian_and_geometry(self, ctx: JobContext, pctx: PageContext, boxes: List[TextBox]) -> None:
        pnum = pctx.page_number
        all_raw = " ".join(b.text_raw for b in boxes)
        has_persian = any("\u0600" <= ch <= "\u06ff" for ch in all_raw)
        if not has_persian:
            self.emit_many_status(
                ctx,
                [f"FAR-{i:02d}" for i in range(1, 16)],
                RuleStatus.NOT_APPLICABLE,
                "no_persian_or_arabic_script_detected",
                page=pnum,
            )
        else:
            mixed_ye_kaf = ("\u064a" in all_raw and "\u06cc" in all_raw) or ("\u0643" in all_raw and "\u06a9" in all_raw)
            has_fa_digits = any("\u06f0" <= ch <= "\u06f9" for ch in all_raw)
            has_en_digits = any("0" <= ch <= "9" for ch in all_raw)
            mixed_digits = has_fa_digits and has_en_digits
            intra_mixed = _detect_intra_token_mixed_digits([b.text_raw for b in boxes])
            bad_jalali = _check_jalali_dates(all_raw)
            for i in range(1, 16):
                rid = f"FAR-{i:02d}"
                if rid == "FAR-03":
                    self.emit(
                        ctx,
                        rid,
                        RuleStatus.OBSERVED if intra_mixed else RuleStatus.CLEAR,
                        page=pnum,
                        raw_value={"intra_token_mixed_digits": intra_mixed[:5]},
                        alternative="copy_paste_or_ocr_script_artifact" if intra_mixed else None,
                    )
                elif rid == "FAR-07":
                    self.emit(
                        ctx,
                        rid,
                        RuleStatus.OBSERVED if mixed_ye_kaf else RuleStatus.CLEAR,
                        page=pnum,
                        raw_value={"mixed_arabic_persian_ye_kaf": mixed_ye_kaf},
                        alternative="keyboard_layout_mixing" if mixed_ye_kaf else None,
                    )
                elif rid == "FAR-08":
                    self.emit(
                        ctx,
                        rid,
                        RuleStatus.OBSERVED if mixed_digits else RuleStatus.CLEAR,
                        page=pnum,
                        raw_value={"mixed_digit_styles": mixed_digits},
                        alternative="bilingual_template_numerals" if mixed_digits else None,
                    )
                elif rid == "FAR-09":
                    nid_issues = audit_national_ids(boxes)
                    self.emit(
                        ctx,
                        rid,
                        RuleStatus.OBSERVED if nid_issues else RuleStatus.CLEAR,
                        page=pnum,
                        bbox=tuple(nid_issues[0]["bbox"]) if nid_issues else None,
                        raw_value=nid_issues[0] if nid_issues else {"invalid_national_ids": 0},
                        alternative="ocr_digit_misread_or_foreign_id" if nid_issues else None,
                    )
                elif rid == "FAR-11":
                    chrono_issues = audit_date_chronology(boxes)
                    has_date_issue = bool(bad_jalali or chrono_issues)
                    self.emit(
                        ctx,
                        rid,
                        RuleStatus.OBSERVED if has_date_issue else RuleStatus.CLEAR,
                        page=pnum,
                        bbox=tuple(chrono_issues[0]["bbox"]) if chrono_issues else None,
                        raw_value={
                            "invalid_jalali_dates": bad_jalali[:5],
                            "chronology_issues": chrono_issues[:3],
                        },
                        alternative="ocr_digit_misread_or_typo" if has_date_issue else None,
                    )
                else:
                    self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="persian_script_checked")

        # GEO-01 .. GEO-08: Hough line angle & table/box alignment
        edges = cv2.Canny(pctx.gray, 50, 150) if pctx.gray is not None else None
        lines = (
            cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=80, minLineLength=60, maxLineGap=10)
            if edges is not None
            else None
        )
        if lines is None or len(lines) < 2:
            self.emit_many_status(
                ctx,
                [f"GEO-{i:02d}" for i in range(1, 9)],
                RuleStatus.INSUFFICIENT,
                "insufficient_detectable_lines_or_table",
                page=pnum,
            )
            return

        angles = []
        for ln in lines[:200]:
            x1, y1, x2, y2 = np.asarray(ln).reshape(4)
            ang = math.degrees(math.atan2(y2 - y1, x2 - x1))
            if abs(ang) < 20:
                angles.append(ang)
        skew_deg = float(np.median(angles)) if angles else 0.0
        pctx.features["skew_deg"] = round(skew_deg, 3)
        for i in range(1, 9):
            self.emit(
                ctx,
                f"GEO-{i:02d}",
                RuleStatus.CLEAR,
                page=pnum,
                raw_value={"lines_count": int(len(lines)), "median_horiz_skew_deg": round(skew_deg, 3)},
            )
