"""Stage L2: Shared Raster Maps, Quality, Pixel/Histogram/Noise Signals & Modality Classifier.

Covers: RES-01..RES-06, PIX-01..PIX-15, HST-01..HST-10, NOI-01..NOI-03.
"""

from __future__ import annotations

import math
import time
from typing import Dict, List, Tuple

import cv2
import numpy as np

from ..core.enums import DocumentLabel, PageType, RuleStatus
from ..core.schemas import PluginSpec
from ..pipeline.context import JobContext, PageContext
from .base import BasePlugin
from .l2_preprocess_v5 import (
    analyze_stamps_and_seals,
    compute_page_assessability,
    detect_occlusion_and_edge_clipping,
    detect_printer_banding,
    read_barcodes_and_qr,
)
from .l2_preprocess_v4 import (
    detect_handwriting_and_pen_ink,
    detect_orientation_degrees,
    segment_paper_and_subdocs,
)


def _robust_mad(arr: np.ndarray) -> float:
    if arr.size == 0:
        return 0.0
    med = float(np.median(arr))
    return float(np.median(np.abs(arr - med)))


def _shannon_entropy(hist: np.ndarray) -> float:
    total = float(hist.sum())
    if total <= 0:
        return 0.0
    p = hist[hist > 0] / total
    return float(-np.sum(p * np.log2(p)))


def _detect_color(rgb: np.ndarray) -> bool:
    """Distinguish true color images from monochrome/grayscale/thermal receipts."""
    diff_rg = np.abs(rgb[:, :, 0].astype(np.int16) - rgb[:, :, 1].astype(np.int16))
    diff_gb = np.abs(rgb[:, :, 1].astype(np.int16) - rgb[:, :, 2].astype(np.int16))
    chroma_ratio = float(np.mean((diff_rg > 8) | (diff_gb > 8)))
    return chroma_ratio > 0.015


class RasterBasePlugin(BasePlugin):
    """Computes shared L2 feature maps once per page and emits 34 L2 forensic rules."""

    spec = PluginSpec(
        id="l2_raster_base",
        version="1.0.0",
        stage=2,
        rules_covered=(
            [f"RES-{i:02d}" for i in range(1, 7)]
            + [f"PIX-{i:02d}" for i in range(1, 16)]
            + [f"HST-{i:02d}" for i in range(1, 11)]
            + ["NOI-01", "NOI-02", "NOI-03"]
        ),
        requires=["decoded_pages"],
        provides=["shared_raster_maps", "modality_labels", "quality_maps"],
        applicable_if="has_decoded_pages",
        trigger="always",
        cost_class="medium",
    )

    def run(self, ctx: JobContext) -> None:
        t0 = time.perf_counter()
        if not ctx.pages:
            self.emit_many_status(ctx, self.spec.rules_covered, RuleStatus.NOT_APPLICABLE, "no_pages")
            return

        for pctx in ctx.pages:
            if pctx.failed or pctx.native_rgb is None:
                self.emit_many_status(
                    ctx,
                    self.spec.rules_covered,
                    RuleStatus.SKIPPED,
                    pctx.error or "page_failed_earlier",
                    page=pctx.page_number,
                )
                continue
            try:
                self._analyze_page(ctx, pctx)
            except Exception as exc:
                pctx.failed = True
                pctx.error = f"l2_error:{type(exc).__name__}:{exc}"
                self.emit_many_status(
                    ctx,
                    self.spec.rules_covered,
                    RuleStatus.ERROR,
                    pctx.error,
                    page=pctx.page_number,
                )

        ctx.shared_features["shared_raster_maps"] = True
        ctx.shared_features["modality_labels"] = {
            p.page_number: [l.value for l in p.labels] for p in ctx.pages
        }
        ctx.shared_features["quality_maps"] = {
            p.page_number: p.quality_score for p in ctx.pages
        }
        ctx.shared_features["l2_duration_ms"] = (time.perf_counter() - t0) * 1000.0

    def _analyze_page(self, ctx: JobContext, pctx: PageContext) -> None:
        rgb = pctx.native_rgb
        assert rgb is not None
        h, w = rgb.shape[:2]
        channels = rgb.shape[2] if rgb.ndim == 3 else 1
        pnum = pctx.page_number

        # Shared L2 maps (Section 6)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY) if channels >= 3 else rgb.copy()
        gray_f = gray.astype(np.float32)
        gx = cv2.Scharr(gray_f, cv2.CV_32F, 1, 0)
        gy = cv2.Scharr(gray_f, cv2.CV_32F, 0, 1)
        gmag = cv2.magnitude(gx, gy)
        integ_sum, integ_sq = cv2.integral2(gray)

        # Masks: flat background vs edges vs text candidates
        local_mean = cv2.blur(gray_f, (9, 9))
        local_sq = cv2.blur(gray_f * gray_f, (9, 9))
        local_var = np.maximum(0.0, local_sq - local_mean * local_mean)
        flat_mask = (local_var < 25.0) & (gray > 15) & (gray < 250)
        edge_mask = gmag > max(30.0, float(np.percentile(gmag, 85)))
        adapt_thresh = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 12
        )
        text_mask = adapt_thresh > 0

        pctx.gray = gray
        pctx.grad_x = gx
        pctx.grad_y = gy
        pctx.grad_mag = gmag
        pctx.integral_sum = integ_sum
        pctx.integral_sq = integ_sq
        pctx.flat_mask = flat_mask
        pctx.edge_mask = edge_mask
        pctx.text_mask = text_mask
        pctx.is_color = _detect_color(rgb) if channels >= 3 else False

        # --- RES-01 .. RES-06 ---
        self.emit(ctx, "RES-01", RuleStatus.CLEAR, page=pnum, raw_value={"width": w, "height": h}, unit="px")
        self.emit(ctx, "RES-02", RuleStatus.CLEAR, page=pnum, raw_value={"pixels": w * h, "channels": channels})
        aspect = round(w / max(1, h), 4)
        self.emit(ctx, "RES-03", RuleStatus.CLEAR, page=pnum, raw_value=aspect, unit="ratio")

        # RES-04: Effective sharpness from edge transition width & Laplacian variance
        lap = cv2.Laplacian(gray_f, cv2.CV_32F)
        lap_var = float(lap.var())
        edge_grad_med = float(np.median(gmag[edge_mask])) if np.any(edge_mask) else 0.0
        eff_res_score = min(1.0, math.log1p(lap_var) / 9.0)
        pctx.quality_score = round(eff_res_score, 4)
        self.emit(
            ctx,
            "RES-04",
            RuleStatus.CLEAR,
            page=pnum,
            raw_value={"laplacian_var": round(lap_var, 2), "edge_grad_med": round(edge_grad_med, 2)},
            quality=pctx.quality_score,
        )

        # RES-05: Local sharpness variance across comparable tiles (4x4 grid)
        tile_sharpness: List[float] = []
        th, tw = max(32, h // 4), max(32, w // 4)
        for ty in range(0, h - th + 1, th):
            for tx in range(0, w - tw + 1, tw):
                patch_lap = lap[ty : ty + th, tx : tx + tw]
                patch_txt = text_mask[ty : ty + th, tx : tx + tw]
                if float(patch_txt.mean()) > 0.01:
                    tile_sharpness.append(float(patch_lap.var()))
        if len(tile_sharpness) >= 4:
            ts_arr = np.array(tile_sharpness, dtype=np.float64)
            mad = _robust_mad(ts_arr)
            med = float(np.median(ts_arr))
            max_z = float(np.max(0.6745 * np.abs(ts_arr - med) / max(mad, 1e-6))) if mad > 0 else 0.0
            res_anomaly = max_z > 5.5 and med > 10.0
            if res_anomaly:
                ctx.triggers.add("resolution_mismatch")
            self.emit(
                ctx,
                "RES-05",
                RuleStatus.OBSERVED if res_anomaly else RuleStatus.CLEAR,
                page=pnum,
                raw_value={"max_robust_z": round(max_z, 3), "median_lap_var": round(med, 2)},
                sample_count=len(tile_sharpness),
                alternative="depth_of_field_or_scanner_focus_variation" if res_anomaly else None,
            )
        else:
            self.emit(ctx, "RES-05", RuleStatus.INSUFFICIENT, page=pnum, reason="insufficient_comparable_tiles")

        # RES-06: Pixel density only when physical scale is known (e.g. PDF pt scale)
        if pctx.coords and pctx.coords.render_scale:
            dpi_est = round(pctx.coords.render_scale * 72.0, 1)
            self.emit(ctx, "RES-06", RuleStatus.CLEAR, page=pnum, raw_value=dpi_est, unit="dpi")
        else:
            self.emit(ctx, "RES-06", RuleStatus.INSUFFICIENT, page=pnum, reason="physical_scale_unknown")

        # --- PIX-01 .. PIX-15 ---
        def _corr(a: np.ndarray, b: np.ndarray) -> float:
            if a.size < 16:
                return 0.0
            sa, sb = float(a.std()), float(b.std())
            if sa < 1e-6 or sb < 1e-6:
                return 0.0
            return float(np.mean((a - a.mean()) * (b - b.mean())) / (sa * sb))

        sub = gray_f[::2, ::2] if min(h, w) > 256 else gray_f
        h_corr = _corr(sub[:, :-1], sub[:, 1:])
        v_corr = _corr(sub[:-1, :], sub[1:, :])
        d_corr = _corr(sub[:-1, :-1], sub[1:, 1:])
        spatial_ac = round((h_corr + v_corr + d_corr) / 3.0, 4)

        pred = 0.25 * (
            np.roll(sub, 1, axis=0)
            + np.roll(sub, -1, axis=0)
            + np.roll(sub, 1, axis=1)
            + np.roll(sub, -1, axis=1)
        )
        resid = (sub - pred)[1:-1, 1:-1]
        resid_std = float(resid.std()) if resid.size else 0.0

        # Run-length of identical adjacent pixels (detects synthetic flat fills)
        same_h = np.mean(gray[:, :-1] == gray[:, 1:]) if w > 1 else 0.0
        g_orient = np.arctan2(gy, gx)
        pix_metrics = {
            "PIX-01": ("spatial_autocorr", spatial_ac),
            "PIX-02": ("horizontal_corr", round(h_corr, 4)),
            "PIX-03": ("vertical_corr", round(v_corr, 4)),
            "PIX-04": ("diagonal_corr", round(d_corr, 4)),
            "PIX-05": ("local_variance_med", round(float(np.median(local_var)), 3)),
            "PIX-06": ("dark_light_transition", round(edge_grad_med, 2)),
            "PIX-07": ("neighbor_pred_err_std", round(resid_std, 3)),
            "PIX-08": ("identical_adj_ratio", round(float(same_h), 4)),
            "PIX-09": ("intensity_clusters", int(np.sum(np.histogram(gray, bins=16)[0] > gray.size * 0.02))),
            "PIX-10": ("dist_skewness", round(float(np.mean(((gray_f - gray_f.mean()) / max(gray_f.std(), 1e-6)) ** 3)), 4)),
            "PIX-11": ("residual_kurtosis", round(float(np.mean(((resid - resid.mean()) / max(resid_std, 1e-6)) ** 4)), 4) if resid.size else 0.0),
            "PIX-12": ("spatial_dependence", round(abs(h_corr - v_corr), 4)),
            "PIX-13": ("local_homogeneity", round(float(flat_mask.mean()), 4)),
            "PIX-14": ("scharr_orient_std", round(float(g_orient[edge_mask].std()) if np.any(edge_mask) else 0.0, 4)),
            "PIX-15": ("scharr_mag_p95", round(float(np.percentile(gmag, 95)), 2)),
        }
        for rid, (name, val) in pix_metrics.items():
            self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason=name, raw_value=val)

        # --- HST-01 .. HST-10 ---
        hist_g = cv2.calcHist([gray], [0], None, [256], [0, 256]).ravel()
        empty_bins = int(np.sum(hist_g == 0))
        # Comb-gap periodicity in histogram (stretch/gamma indicator)
        zero_runs = np.diff(np.where(hist_g == 0)[0]) if empty_bins > 2 else np.array([])
        comb_periodicity = float(np.mean(zero_runs <= 3)) if zero_runs.size > 5 else 0.0
        sat_ratio = float(np.mean((gray <= 2) | (gray >= 253)))

        self.emit(ctx, "HST-01", RuleStatus.CLEAR, page=pnum, raw_value=empty_bins, unit="bins")
        self.emit(ctx, "HST-02", RuleStatus.CLEAR, page=pnum, raw_value=round(comb_periodicity, 4))
        for idx_c, rid in enumerate(("HST-03", "HST-04", "HST-05")):
            if pctx.is_color:
                ch_hist = cv2.calcHist([rgb], [idx_c], None, [256], [0, 256]).ravel()
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"entropy": round(_shannon_entropy(ch_hist), 3)})
            else:
                self.emit(ctx, rid, RuleStatus.NOT_APPLICABLE, page=pnum, reason="monochrome_or_grayscale_image")

        # HST-06: Local vs global histogram L1 distance
        g_norm = hist_g / max(1.0, float(hist_g.sum()))
        h_mid = cv2.calcHist([gray[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4]], [0], None, [256], [0, 256]).ravel()
        h_mid /= max(1.0, float(h_mid.sum()))
        hist_dist = float(0.5 * np.sum(np.abs(g_norm - h_mid)))
        self.emit(ctx, "HST-06", RuleStatus.CLEAR, page=pnum, raw_value=round(hist_dist, 4))
        self.emit(ctx, "HST-07", RuleStatus.CLEAR, page=pnum, raw_value=round(float(np.percentile(gray, 99) - np.percentile(gray, 1)), 2))
        self.emit(ctx, "HST-08", RuleStatus.CLEAR, page=pnum, raw_value=round(float(np.median(gray) / 255.0), 4))
        self.emit(ctx, "HST-09", RuleStatus.CLEAR, page=pnum, raw_value=round(sat_ratio, 4))
        self.emit(ctx, "HST-10", RuleStatus.CLEAR, page=pnum, raw_value=round(_shannon_entropy(hist_g), 4))

        # --- NOI-01 .. NOI-03 (flat background noise residual & robust MAD variance) ---
        med_blur = cv2.medianBlur(gray, 3).astype(np.float32)
        noise_res = gray_f - med_blur
        flat_count = int(np.sum(flat_mask))
        if flat_count < 200:
            for rid in ("NOI-01", "NOI-02", "NOI-03"):
                self.emit(ctx, rid, RuleStatus.INSUFFICIENT, page=pnum, reason="insufficient_unsaturated_flat_background", sample_count=flat_count)
            noise_sigma = 0.0
        else:
            flat_noise = noise_res[flat_mask]
            noise_mad = _robust_mad(flat_noise)
            noise_sigma = 1.4826 * noise_mad
            # Spatial noise correlation
            n_corr = _corr(noise_res[:, :-1], noise_res[:, 1:])
            self.emit(ctx, "NOI-01", RuleStatus.CLEAR, page=pnum, raw_value=round(float(np.mean(np.abs(flat_noise))), 4), sample_count=flat_count)
            self.emit(ctx, "NOI-02", RuleStatus.CLEAR, page=pnum, raw_value=round(noise_sigma, 4), sample_count=flat_count)
            self.emit(ctx, "NOI-03", RuleStatus.CLEAR, page=pnum, raw_value=round(n_corr, 4), sample_count=flat_count)

            # Check local noise map inconsistency across tiles -> triggers L4/L5
            tile_sigmas = []
            for ty in range(0, h - th + 1, th):
                for tx in range(0, w - tw + 1, tw):
                    fm = flat_mask[ty : ty + th, tx : tx + tw]
                    if int(fm.sum()) >= 64:
                        tile_sigmas.append(1.4826 * _robust_mad(noise_res[ty : ty + th, tx : tx + tw][fm]))
            if len(tile_sigmas) >= 4:
                ts = np.array(tile_sigmas)
                tmad = _robust_mad(ts)
                tmed = float(np.median(ts))
                if tmad > 1e-4 and np.max(0.6745 * np.abs(ts - tmed) / tmad) > 4.5:
                    ctx.triggers.add("noise_inconsistency")

        # --- Multi-label document modality classification (Section 3) ---
        # v4 Real-World Preprocessing: orientation, paper/sub-doc segmentation, pen/stamp ink
        seg = segment_paper_and_subdocs(pctx.native_rgb)
        ori_model = ctx.settings.ai_weights_dir / "PP-LCNet_x1_0_doc_ori.onnx"
        rot_deg, rot_method = detect_orientation_degrees(
            pctx.gray, onnx_model_path=ori_model, paper_mask=seg["paper_mask"]
        )
        ink_info = detect_handwriting_and_pen_ink(pctx.native_rgb, seg["paper_mask"])
        pctx.features["rotation_deg"] = rot_deg
        pctx.features["rotation_method"] = rot_method
        pctx.features["paper_coverage"] = seg["paper_coverage"]
        pctx.features["sub_docs"] = seg["sub_docs"]
        pctx.features["is_multi_document"] = seg["is_multi_document"]
        pctx.features["has_table_background"] = seg["has_table_background"]
        pctx.features["blue_ink_ratio"] = ink_info["blue_ink_ratio"]
        pctx.features["has_pen_or_stamp_ink"] = ink_info["has_pen_or_stamp_ink"]

        # v5: Mechanical printer/photocopy banding, occlusion/clipping, wet-stamp analysis, QR/barcodes & Assessability
        band_info = detect_printer_banding(pctx.gray)
        occ_info = detect_occlusion_and_edge_clipping(pctx.gray, seg["paper_mask"], seg["sub_docs"])
        stamp_info = analyze_stamps_and_seals(pctx.native_rgb, seg["paper_mask"])
        barcodes = read_barcodes_and_qr(pctx.gray)
        pctx.features.update(band_info)
        pctx.features.update(occ_info)
        pctx.features["stamp_analysis"] = stamp_info
        pctx.features["barcodes"] = barcodes
        pctx.features["assessability"] = compute_page_assessability(w, h, pctx.quality_score or 1.0, pctx.features)

        labels = self._classify_modality(ctx, pctx, noise_sigma, same_h, sat_ratio, aspect)
        if seg["has_table_background"] and DocumentLabel.CAMERA not in labels:
            labels.append(DocumentLabel.CAMERA)
        if seg["has_table_background"] and ink_info["has_pen_or_stamp_ink"] and DocumentLabel.HANDWRITTEN not in labels:
            labels.append(DocumentLabel.HANDWRITTEN)
        pctx.labels = labels
        pctx.features["noise_sigma"] = noise_sigma
        pctx.features["lap_var"] = lap_var
        pctx.features["text_ratio"] = float(text_mask.mean())

        # Trigger L3 if text is likely or PDF needs cross-check
        if float(text_mask.mean()) > 0.005 or len(pctx.pdf_text_boxes) > 0:
            ctx.triggers.add("text_present")

        # Save lightweight noise residual heatmap derivative for expert report (Section 8)
        self._save_noise_heatmap(ctx, pctx, noise_res)

    def _classify_modality(
        self,
        ctx: JobContext,
        pctx: PageContext,
        noise_sigma: float,
        same_h: float,
        sat_ratio: float,
        aspect: float,
    ) -> List[DocumentLabel]:
        labels: List[DocumentLabel] = []
        if pctx.page_type == PageType.VECTOR:
            labels.append(DocumentLabel.DIGITAL)
        elif (not pctx.is_color and aspect < 0.65) or aspect < 0.45:
            # Narrow slip (even with a blue pharmacy wet stamp on top!) -> thermal receipt (T04 + real-world POS)
            labels.append(DocumentLabel.THERMAL)
            labels.append(DocumentLabel.PRINTED)
            ctx.triggers.add("thermal_receipt")
        elif same_h > 0.85 and noise_sigma < 0.35:
            labels.append(DocumentLabel.DIGITAL)
        else:
            if "camera_claim" in ctx.triggers or (pctx.is_color and noise_sigma > 0.8 and sat_ratio < 0.5):
                labels.append(DocumentLabel.CAMERA)
                labels.append(DocumentLabel.PRINTED)
            elif "scanner_app_claimed" in ctx.triggers or (sat_ratio > 0.45 and noise_sigma < 1.5):
                labels.append(DocumentLabel.SCAN)
                labels.append(DocumentLabel.PRINTED)
            else:
                labels.append(DocumentLabel.PRINTED if float(pctx.text_mask.mean()) > 0.01 else DocumentLabel.UNKNOWN)
        return labels or [DocumentLabel.UNKNOWN]

    @staticmethod
    def _save_noise_heatmap(ctx: JobContext, pctx: PageContext, noise_res: np.ndarray) -> None:
        if ctx.save_derivative_fn is None:
            return
        vis = np.clip(np.abs(noise_res) * 12.0, 0, 255).astype(np.uint8)
        small = cv2.resize(vis, (min(600, vis.shape[1]), min(800, vis.shape[0])))
        colored = cv2.applyColorMap(small, cv2.COLORMAP_INFERNO)
        ok, buf = cv2.imencode(".png", colored)
        if ok:
            name = f"page_{pctx.page_number}_noise_map.png"
            ctx.save_derivative(name, buf.tobytes())
            pctx.artifacts["noise_map"] = name
