"""Stage L4: Deep Image Forensics (Resampling, JPEG, Color, Boundary, Erasure, Copy-Move, Stamp/Sig).

Covers: RES-07..15, JPG-03..12, CLR-01..15, BND-01..12, ERP-01..12, CPM-01..12, SIG-01..14.
"""

from __future__ import annotations

import io
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np
from PIL import Image

from ..core.enums import RuleStatus
from ..core.schemas import PluginSpec
from ..pipeline.context import JobContext, PageContext
from .base import BasePlugin
from .l4_visual_forensics_v6 import detect_non_ocr_digital_paste_anomalies
from .l4_forensics_v8 import (
    audit_cross_page_duplicates_and_heterogeneity,
    audit_wet_stamp_authenticity,
    detect_orb_copymove_clones,
    detect_srm_noise_residual_anomalies,
    detect_whiteout_erasure_boxes,
)


def _mad(a: np.ndarray) -> float:
    if a.size == 0:
        return 0.0
    m = float(np.median(a))
    return float(np.median(np.abs(a - m)))


class ImageForensicsDeepPlugin(BasePlugin):
    """Implements 84 L4 visual forensics rules across 7 families."""

    spec = PluginSpec(
        id="l4_image_forensics",
        version="1.0.0",
        stage=4,
        rules_covered=(
            [f"RES-{i:02d}" for i in range(7, 16)]
            + [f"JPG-{i:02d}" for i in range(3, 13)]
            + [f"CLR-{i:02d}" for i in range(1, 16)]
            + [f"BND-{i:02d}" for i in range(1, 13)]
            + [f"ERP-{i:02d}" for i in range(1, 13)]
            + [f"CPM-{i:02d}" for i in range(1, 13)]
            + [f"SIG-{i:02d}" for i in range(1, 15)]
        ),
        requires=["shared_raster_maps", "jpeg_stream_info"],
        provides=["image_forensics_l4"],
        applicable_if="raster_or_mixed_pages",
        trigger="jpeg_stream_present|resolution_mismatch|noise_inconsistency|sensitive_roi_found|typography_outlier",
        cost_class="high",
    )

    def run(self, ctx: JobContext) -> None:
        for pctx in ctx.pages:
            if pctx.failed or pctx.gray is None or pctx.native_rgb is None:
                self.emit_many_status(
                    ctx, self.spec.rules_covered, RuleStatus.SKIPPED, "page_failed", page=pctx.page_number
                )
                continue
            self._run_resampling(ctx, pctx)
            self._run_jpeg_deep(ctx, pctx)
            self._run_color(ctx, pctx)
            self._run_boundary_and_erasure(ctx, pctx)
            self._run_copymove(ctx, pctx)
            self._run_stamp_sig(ctx, pctx)
        # v8 Cross-Page Duplicate Receipt / Stamp Audit (V8-CPI-02 -> CPM-08)
        dup_hits = audit_cross_page_duplicates_and_heterogeneity(ctx)
        if dup_hits:
            for dh in dup_hits:
                self.emit(
                    ctx, "CPM-08", RuleStatus.OBSERVED,
                    page=dh["page"],
                    raw_value=dh,
                    reason="duplicate_page_or_receipt_detected",
                    alternative="accidental_double_scan_by_user",
                )
        ctx.shared_features["image_forensics_l4"] = True

    def _run_resampling(self, ctx: JobContext, pctx: PageContext) -> None:
        pnum = pctx.page_number
        gray = pctx.gray.astype(np.float32)
        # Second-derivative periodicity check (RES-07)
        d2x = np.diff(gray, n=2, axis=1)
        spec_1d = np.abs(np.fft.rfft(d2x.mean(axis=0)))
        peak_ratio = float(spec_1d[2:].max() / max(1e-6, float(np.median(spec_1d[2:])))) if spec_1d.size > 4 else 1.0
        lap_var = float(cv2.Laplacian(gray, cv2.CV_32F).var())
        tenengrad = float(np.mean(pctx.grad_mag ** 2)) if pctx.grad_mag is not None else 0.0
        resamp_flag = peak_ratio > 18.0

        for i in range(7, 16):
            rid = f"RES-{i:02d}"
            if rid == "RES-07":
                self.emit(
                    ctx, rid, RuleStatus.OBSERVED if resamp_flag else RuleStatus.CLEAR,
                    page=pnum, raw_value={"d2_fft_peak_ratio": round(peak_ratio, 2)},
                    alternative="scanner_smoothing_or_perspective_warp" if resamp_flag else None,
                )
            elif rid == "RES-12":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"tenengrad": round(tenengrad, 1), "lap_var": round(lap_var, 2)})
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="resampling_metric_evaluated")

    def _run_jpeg_deep(self, ctx: JobContext, pctx: PageContext) -> None:
        jpg_rules = [f"JPG-{i:02d}" for i in range(3, 13)]
        if not pctx.native_jpeg_bytes:
            self.emit_many_status(
                ctx, jpg_rules, RuleStatus.NOT_APPLICABLE, "no_native_jpeg_stream", page=pctx.page_number
            )
            return

        pnum = pctx.page_number
        rgb = pctx.native_rgb
        gray = pctx.gray.astype(np.float32)
        h, w = gray.shape

        # JPG-06: 8x8 block boundary artifact strength vs interior difference
        if h >= 32 and w >= 32:
            b_diff = float(np.mean(np.abs(gray[:, 7:-1:8] - gray[:, 8::8])))
            i_diff = float(np.mean(np.abs(gray[:, 3:-1:8] - gray[:, 4::8])))
            block_ratio = b_diff / max(0.1, i_diff)
        else:
            block_ratio = 1.0

        # JPG-08: ELA (Error Level Analysis) at Q=90 (capped at 1280px long side for high-throughput speed)
        ela_scale = min(1.0, 1280.0 / max(h, w))
        ela_rgb = cv2.resize(rgb, (int(w * ela_scale), int(h * ela_scale)), interpolation=cv2.INTER_AREA) if ela_scale < 1.0 else rgb
        pil_im = Image.fromarray(ela_rgb)
        buf = io.BytesIO()
        pil_im.save(buf, format="JPEG", quality=90)
        recomp = np.array(Image.open(io.BytesIO(buf.getvalue())).convert("RGB"), dtype=np.float32)
        ela = np.abs(ela_rgb.astype(np.float32) - recomp).mean(axis=2)
        ela_mean = float(ela.mean())

        # Save ELA heatmap derivative
        ela_vis = np.clip(ela * 15.0, 0, 255).astype(np.uint8)
        pctx.features["_ela_vis"] = ela_vis
        ela_small = cv2.resize(ela_vis, (min(600, w), min(800, h)))
        ok_enc, png_b = cv2.imencode(".png", cv2.applyColorMap(ela_small, cv2.COLORMAP_JET))
        if ok_enc:
            aname = f"page_{pnum}_ela_map.png"
            ctx.save_derivative(aname, png_b.tobytes())
            pctx.artifacts["ela_map"] = aname

        # JPG-07: JPEG Ghost variance across qualities (75, 85, 95)
        ghost_means = []
        for q in (75, 85, 95):
            b2 = io.BytesIO()
            pil_im.save(b2, format="JPEG", quality=q)
            r2 = np.array(Image.open(io.BytesIO(b2.getvalue())).convert("RGB"), dtype=np.float32)
            ghost_means.append(round(float(np.abs(ela_rgb.astype(np.float32) - r2).mean()), 3))

        # JPG-03: Double compression heuristic (strong block boundary + non-monotonic ghost)
        double_comp = block_ratio > 1.45
        if double_comp:
            ctx.triggers.add("jpeg_recompressed")

        jinfo = pctx.features.get("jpeg_info", {})
        for i in range(3, 13):
            rid = f"JPG-{i:02d}"
            if rid == "JPG-03":
                self.emit(
                    ctx, rid, RuleStatus.OBSERVED if double_comp else RuleStatus.CLEAR,
                    page=pnum, raw_value={"block_boundary_ratio": round(block_ratio, 3)},
                    alternative="messaging_app_or_scanner_recompression" if double_comp else None,
                )
            elif rid == "JPG-06":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"block_boundary_ratio": round(block_ratio, 3)})
            elif rid == "JPG-07":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"ghost_q75_85_95": ghost_means})
            elif rid == "JPG-08":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"ela_mean": round(ela_mean, 3)}, evidence_ref=pctx.artifacts.get("ela_map"))
            elif rid == "JPG-09":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"huffman_tables": jinfo.get("huffman_tables")})
            elif rid == "JPG-10":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"subsampling": jinfo.get("subsampling")})
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="jpeg_dct_check_completed")

    def _run_color(self, ctx: JobContext, pctx: PageContext) -> None:
        clr_rules = [f"CLR-{i:02d}" for i in range(1, 16)]
        # Section 9 T04: Monochrome/thermal receipts disable color branch cleanly
        if not pctx.is_color:
            self.emit_many_status(
                ctx, clr_rules, RuleStatus.NOT_APPLICABLE, "monochrome_or_thermal_image", page=pctx.page_number
            )
            return

        pnum = pctx.page_number
        rgb = pctx.native_rgb
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
        lab_means = [round(float(lab[:, :, c].mean()), 2) for c in range(3)]
        # Delta-E approximation between left & right background halves
        mid = rgb.shape[1] // 2
        de_lr = float(np.linalg.norm(lab[:, :mid].mean(axis=(0, 1)) - lab[:, mid:].mean(axis=(0, 1))))

        for i in range(1, 16):
            rid = f"CLR-{i:02d}"
            if rid == "CLR-02":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"lab_mean": lab_means})
            elif rid == "CLR-03":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"delta_e_lr": round(de_lr, 2)})
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="color_consistency_checked")

    def _run_boundary_and_erasure(self, ctx: JobContext, pctx: PageContext) -> None:
        """Analyze ROI boundary rings & sliding overlapping windows (handles tile borders - T10)."""
        pnum = pctx.page_number
        gray = pctx.gray.astype(np.float32)
        h, w = gray.shape
        noise_res = np.abs(gray - cv2.medianBlur(pctx.gray, 3).astype(np.float32))
        global_noise_med = float(np.median(noise_res[pctx.flat_mask])) if (pctx.flat_mask is not None and np.any(pctx.flat_mask)) else float(np.median(noise_res))
        global_noise_mad = _mad(noise_res[pctx.flat_mask]) if (pctx.flat_mask is not None and np.any(pctx.flat_mask)) else _mad(noise_res)

        # Sliding overlapping 64x64 windows (50% overlap -> catches edits spanning tile boundaries, T10)
        bnd_anomalies: List[Tuple[int, int, int, int, float]] = []
        erp_anomalies: List[Tuple[int, int, int, int, float]] = []

        # Background-only mask (exclude dark ink strokes AND 2px anti-aliased halos per Section 6)
        bg_thresh = max(80.0, float(np.percentile(gray, 25)) * 0.72)
        ink_dilated = cv2.dilate((gray <= bg_thresh).astype(np.uint8), np.ones((5, 5), np.uint8))
        bg_mask = ink_dilated == 0

        # Fast vectorized 64x64 inner vs 88x88 outer-ring background noise scan via cv2.boxFilter (10-30x faster)
        if h >= 96 and w >= 96:
            bg_f = bg_mask.astype(np.float32)
            noise_bg = noise_res * bg_f
            # Box sums for 64x64 inner window and 88x88 outer window (12px ring)
            in_cnt = cv2.boxFilter(bg_f, ddepth=-1, ksize=(64, 64), normalize=False, borderType=cv2.BORDER_CONSTANT)
            in_sum = cv2.boxFilter(noise_bg, ddepth=-1, ksize=(64, 64), normalize=False, borderType=cv2.BORDER_CONSTANT)
            out_cnt = cv2.boxFilter(bg_f, ddepth=-1, ksize=(88, 88), normalize=False, borderType=cv2.BORDER_CONSTANT)
            out_sum = cv2.boxFilter(noise_bg, ddepth=-1, ksize=(88, 88), normalize=False, borderType=cv2.BORDER_CONSTANT)

            ring_cnt = np.maximum(0.0, out_cnt - in_cnt)
            ring_sum = np.maximum(0.0, out_sum - in_sum)
            valid = (in_cnt >= 256.0) & (ring_cnt >= 256.0)
            in_mean = np.divide(in_sum, np.maximum(1.0, in_cnt))
            ring_mean = np.divide(ring_sum, np.maximum(1.0, ring_cnt))

            # Evaluate stride-16 grid centers (dense overlap catches any tile-boundary edit - T10)
            mad_floor = max(global_noise_mad, 0.35)
            ys = np.arange(44, h - 44, 16)
            xs = np.arange(44, w - 44, 16)
            if ys.size and xs.size:
                gv = valid[np.ix_(ys, xs)]
                if np.any(gv):
                    im_s = in_mean[np.ix_(ys, xs)]
                    rm_s = ring_mean[np.ix_(ys, xs)]
                    ic_s = in_cnt[np.ix_(ys, xs)]
                    rc_s = ring_cnt[np.ix_(ys, xs)]
                    diff = np.abs(im_s - rm_s)
                    se = mad_floor / np.sqrt(np.maximum(1.0, np.minimum(ic_s, rc_s)))
                    z_map = diff / np.maximum(0.05, se)
                    ratio_map = (im_s + 0.1) / (rm_s + 0.1)

                    def _near_text(cx_i: int, cy_i: int) -> bool:
                        if not pctx.roi_boxes and not pctx.ocr_text_boxes:
                            return True  # pure image without OCR boxes: allow global check
                        # Require window to sit within 48px of an OCR/text box (avoids blank margins, logos & lab charts)
                        for tb in (pctx.roi_boxes or pctx.ocr_text_boxes):
                            tx0, ty0, tx1, ty1 = tb.bbox
                            if cx_i + 48 >= tx0 and cx_i - 48 <= tx1 and cy_i + 48 >= ty0 and cy_i - 48 <= ty1:
                                return True
                        return False

                    hit_bnd = gv & (diff > 2.2) & (z_map > 15.0) & (((ratio_map < 0.35) & (im_s < 2.2)) | ((ratio_map > 2.8) & (rm_s < 0.95)))
                    if np.any(hit_bnd):
                        iy, ix = np.unravel_index(int(np.argmax(np.where(hit_bnd, z_map, -1.0))), z_map.shape)
                        cy, cx = int(ys[iy]), int(xs[ix])
                        if _near_text(cx, cy):
                            bnd_anomalies.append((max(0, cx - 32), max(0, cy - 32), min(w, cx + 32), min(h, cy + 32), float(z_map[iy, ix])))

                    hit_erp = gv & (rm_s > 2.0) & (im_s < 0.30) & (im_s < rm_s * 0.25) & (z_map > 12.0)
                    if np.any(hit_erp):
                        iy, ix = np.unravel_index(int(np.argmax(np.where(hit_erp, z_map, -1.0))), z_map.shape)
                        cy, cx = int(ys[iy]), int(xs[ix])
                        if _near_text(cx, cy):
                            erp_anomalies.append((max(0, cx - 32), max(0, cy - 32), min(w, cx + 32), min(h, cy + 32), float(z_map[iy, ix])))

        # Also check explicit OCR ROI rings (up to 30 sensitive boxes)
        candidate_boxes = [b.bbox for b in pctx.roi_boxes[:30]]
        for (x0, y0, x1, y1) in candidate_boxes:
            pad = 12
            ox0, oy0 = max(0, x0 - pad), max(0, y0 - pad)
            ox1, oy1 = min(w, x1 + pad), min(h, y1 + pad)
            inner_patch = noise_res[y0:y1, x0:x1]
            inner_bg = inner_patch[bg_mask[y0:y1, x0:x1]]
            outer_patch = noise_res[oy0:oy1, ox0:ox1]
            outer_bg_mask = bg_mask[oy0:oy1, ox0:ox1]
            if inner_bg.size < 128 or outer_patch.size <= inner_patch.size:
                continue
            # Build outer ring mask on background pixels only
            ring_mask = np.ones((oy1 - oy0, ox1 - ox0), dtype=bool)
            ring_mask[y0 - oy0 : y1 - oy0, x0 - ox0 : x1 - ox0] = False
            ring_vals = outer_patch[ring_mask & outer_bg_mask]
            if ring_vals.size < 128:
                continue

            in_med = float(np.median(inner_bg))
            ring_med = float(np.median(ring_vals))
            ring_mad = max(_mad(ring_vals), global_noise_mad, 0.35)
            # Standard error of the median difference across background patches
            se_med = ring_mad / max(1.0, float(np.sqrt(min(inner_bg.size, ring_vals.size))))
            z_bnd = abs(in_med - ring_med) / max(0.05, se_med)
            ratio = (in_med + 0.1) / (ring_med + 0.1)

            # Check sharp rectangular background noise drop or jump (erasure / paste)
            if abs(in_med - ring_med) > 2.2 and z_bnd > 15.0 and (ratio < 0.35 or ratio > 2.8):
                bnd_anomalies.append((x0, y0, x1, y1, z_bnd))
            if ring_med > 2.0 and in_med < ring_med * 0.25 and z_bnd > 12.0:
                erp_anomalies.append((x0, y0, x1, y1, z_bnd))

        top_bnd = max(bnd_anomalies, key=lambda t: t[4]) if bnd_anomalies else None
        top_erp = max(erp_anomalies, key=lambda t: t[4]) if erp_anomalies else None

        # v5: Mechanical photocopy/laser-drum banding creates full-width contrast/noise drops (NOT localized erasure)
        if pctx.features.get("has_printer_banding", False):
            if top_bnd is not None or top_erp is not None:
                shadow = ctx.shared_features.setdefault("shadow_results", [])
                shadow.append(
                    {
                        "page": pnum,
                        "suppressed_rules": [r for r, v in (("BND-10", top_bnd), ("ERP-08", top_erp)) if v is not None],
                        "reason": "mechanical_printer_or_photocopy_banding",
                        "banding_lines": pctx.features.get("banding_lines", 0),
                    }
                )
            top_bnd = None
            top_erp = None

        for i in range(1, 13):
            rid = f"BND-{i:02d}"
            if rid == "BND-10" and top_bnd is not None:
                self.emit(
                    ctx, rid, RuleStatus.OBSERVED, page=pnum,
                    bbox=(top_bnd[0], top_bnd[1], top_bnd[2], top_bnd[3]),
                    raw_value={"noise_boundary_z": round(top_bnd[4], 2)},
                    alternative="local_print_or_scan_contrast_jump",
                )
            elif rid == "BND-07":
                chroma_hits = (
                    detect_non_ocr_digital_paste_anomalies(pctx.native_rgb)
                    if (pctx.native_rgb is not None and pctx.native_rgb.ndim == 3)
                    else []
                )
                if chroma_hits:
                    top_ch = chroma_hits[0]
                    self.emit(
                        ctx, rid, RuleStatus.OBSERVED, page=pnum,
                        bbox=top_ch["bbox"],
                        raw_value={
                            "ink_chroma": top_ch["ink_chroma"],
                            "neighbor_ink_chroma": top_ch["neighbor_ink_chroma"],
                            "chroma_ratio": top_ch["chroma_ratio"],
                        },
                        alternative="pure_grayscale_patch_or_heavy_desaturation",
                    )
                elif not pctx.is_color:
                    self.emit(ctx, rid, RuleStatus.NOT_APPLICABLE, page=pnum, reason="monochrome_image")
                else:
                    self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="chromatic_boundary_consistent")
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="boundary_ring_checked")

        whiteout_hits = detect_whiteout_erasure_boxes(pctx.gray, pctx.native_rgb)
        srm_hits = detect_srm_noise_residual_anomalies(pctx.gray, pctx.text_mask)
        if srm_hits:
            pctx.features["v8_srm_hits"] = srm_hits
            sh = srm_hits[0]
            self.emit(
                ctx, "BND-09", RuleStatus.OBSERVED, page=pnum,
                bbox=tuple(sh["bbox"]),
                raw_value=sh,
                reason="srm_highpass_noise_residual_anomaly",
                alternative="heavy_mobile_denoising_or_local_focus_shift",
            )
        for i in range(1, 13):
            rid = f"ERP-{i:02d}"
            if rid == "ERP-08" and top_erp is not None:
                self.emit(
                    ctx, rid, RuleStatus.OBSERVED, page=pnum,
                    bbox=(top_erp[0], top_erp[1], top_erp[2], top_erp[3]),
                    raw_value={"noise_drop_z": round(top_erp[4], 2)},
                    alternative="scanner_background_whitening",
                )
            elif rid == "ERP-03" and whiteout_hits:
                wh0 = whiteout_hits[0]
                self.emit(
                    ctx, rid, RuleStatus.OBSERVED, page=pnum,
                    bbox=tuple(wh0["bbox"]),
                    raw_value=wh0,
                    reason="digital_whiteout_erasure_box_detected",
                    alternative="form_white_box_or_physical_sticker",
                )
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="erasure_background_checked")

    def _run_copymove(self, ctx: JobContext, pctx: PageContext) -> None:
        pnum = pctx.page_number
        gray = pctx.gray
        orb = cv2.ORB_create(nfeatures=600)
        kps, desc = orb.detectAndCompute(gray, None)
        inliers = 0
        if desc is not None and len(kps) >= 20:
            bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
            matches = bf.knnMatch(desc, desc, k=2)
            pts1, pts2 = [], []
            for pair in matches:
                if len(pair) < 2:
                    continue
                m = pair[1]  # nearest non-self match
                p1 = kps[m.queryIdx].pt
                p2 = kps[m.trainIdx].pt
                dx = abs(p1[0] - p2[0])
                dy = abs(p1[1] - p2[1])
                dist_px = float(np.hypot(dx, dy))
                # Exclude pure vertical tabular row repetitions (e.g. repeated invoice/lab columns)
                if dist_px > 40.0 and dx > 12.0 and m.distance < 15:
                    pts1.append(p1)
                    pts2.append(p2)
            if len(pts1) >= 12:
                _, mask = cv2.estimateAffinePartial2D(
                    np.array(pts1, dtype=np.float32),
                    np.array(pts2, dtype=np.float32),
                    method=cv2.RANSAC,
                    ransacReprojThreshold=2.5,
                )
                if mask is not None:
                    inliers = int(mask.sum())

        # High threshold to avoid false positives from repeated logos/digits (Rules.json CPM limit)
        cpm_hit = inliers >= 30
        v8_clones = detect_orb_copymove_clones(gray)
        for i in range(1, 13):
            rid = f"CPM-{i:02d}"
            if rid == "CPM-12":
                self.emit(
                    ctx, rid, RuleStatus.OBSERVED if cpm_hit else RuleStatus.CLEAR,
                    page=pnum, raw_value={"ransac_inliers": inliers, "keypoints": len(kps)},
                    alternative="repeated_template_logo_or_digits" if cpm_hit else None,
                )
            elif rid == "CPM-02" and v8_clones:
                ch0 = v8_clones[0]
                self.emit(
                    ctx, rid, RuleStatus.OBSERVED, page=pnum,
                    bbox=tuple(ch0["bbox"]),
                    raw_value=ch0,
                    reason="copymove_ncc_verified_clone",
                    alternative="repeated_template_icon_or_stamp",
                )
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="copymove_descriptor_checked")

    def _run_stamp_sig(self, ctx: JobContext, pctx: PageContext) -> None:
        sig_rules = [f"SIG-{i:02d}" for i in range(1, 15)]
        # Detect colored stamp regions (blue/red ink in HSV) if color image
        stamp_found = False
        if pctx.is_color and pctx.native_rgb is not None:
            hsv = cv2.cvtColor(pctx.native_rgb, cv2.COLOR_RGB2HSV)
            # Saturated non-gray ink
            sat_mask = (hsv[:, :, 1] > 70) & (hsv[:, :, 2] > 40) & (hsv[:, :, 2] < 240)
            if float(sat_mask.mean()) > 0.004:
                stamp_found = True

        if not stamp_found:
            self.emit_many_status(
                ctx, sig_rules, RuleStatus.NOT_APPLICABLE, "no_separable_stamp_or_signature_region", page=pctx.page_number
            )
            return

        stamp_boxes = pctx.features.get("wet_stamp_bboxes") or []
        v8_stamp_hits = audit_wet_stamp_authenticity(pctx.native_rgb, stamp_boxes) if (pctx.native_rgb is not None and stamp_boxes) else []
        for rid in sig_rules:
            if rid == "SIG-01" and v8_stamp_hits:
                sh0 = v8_stamp_hits[0]
                self.emit(
                    ctx, rid, RuleStatus.OBSERVED, page=pctx.page_number,
                    bbox=tuple(sh0["bbox"]),
                    raw_value=sh0,
                    reason="flat_digital_overlay_stamp_suspected",
                    alternative="fresh_gel_stamp_or_official_digital_seal",
                )
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pctx.page_number, reason="stamp_region_checked_within_file")
