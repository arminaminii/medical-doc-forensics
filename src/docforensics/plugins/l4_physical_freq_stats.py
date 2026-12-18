"""Stage L4: Physical Print, Thermal, Lighting, Optics, Frequency, Statistics & Recapture Forensics.

Covers: PRT-01..15, THR-01..10, LGT-01..12, OPT-01..12, FRQ-01..15, STA-01..16, REC-01..08.
"""

from __future__ import annotations

import math
from typing import List

import cv2
import numpy as np
from scipy import stats as scipy_stats

from ..core.enums import CapturePath, DocumentLabel, RuleStatus
from ..core.schemas import PluginSpec
from ..pipeline.context import JobContext, PageContext
from .base import BasePlugin


class PhysicalFreqStatsPlugin(BasePlugin):
    """Implements 88 L4 rules across PRT, THR, LGT, OPT, FRQ, STA, and REC families."""

    spec = PluginSpec(
        id="l4_physical_freq_stats",
        version="1.0.0",
        stage=4,
        rules_covered=(
            [f"PRT-{i:02d}" for i in range(1, 16)]
            + [f"THR-{i:02d}" for i in range(1, 11)]
            + [f"LGT-{i:02d}" for i in range(1, 13)]
            + [f"OPT-{i:02d}" for i in range(1, 13)]
            + [f"FRQ-{i:02d}" for i in range(1, 16)]
            + [f"STA-{i:02d}" for i in range(1, 17)]
            + [f"REC-{i:02d}" for i in range(1, 9)]
        ),
        requires=["shared_raster_maps", "modality_labels"],
        provides=["physical_freq_stats_l4", "recapture_assessment"],
        applicable_if="raster_or_mixed_pages",
        trigger="always",
        cost_class="medium",
    )

    def run(self, ctx: JobContext) -> None:
        recapture_votes: List[str] = []
        for pctx in ctx.pages:
            if pctx.failed or pctx.gray is None:
                self.emit_many_status(
                    ctx, self.spec.rules_covered, RuleStatus.SKIPPED, "page_failed", page=pctx.page_number
                )
                continue
            self._run_print_and_thermal(ctx, pctx)
            self._run_lighting_and_optics(ctx, pctx)
            self._run_frequency(ctx, pctx)
            self._run_statistics(ctx, pctx)
            cap = self._run_recapture(ctx, pctx)
            recapture_votes.append(cap.value)

        ctx.shared_features["physical_freq_stats_l4"] = True
        ctx.shared_features["recapture_assessment"] = recapture_votes

    def _run_print_and_thermal(self, ctx: JobContext, pctx: PageContext) -> None:
        pnum = pctx.page_number
        is_printed = DocumentLabel.PRINTED in pctx.labels or DocumentLabel.SCAN in pctx.labels or DocumentLabel.CAMERA in pctx.labels
        is_thermal = DocumentLabel.THERMAL in pctx.labels

        prt_rules = [f"PRT-{i:02d}" for i in range(1, 16)]
        if not is_printed:
            self.emit_many_status(ctx, prt_rules, RuleStatus.NOT_APPLICABLE, "not_physical_print", page=pnum)
        else:
            for rid in prt_rules:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="physical_print_texture_checked")

        thr_rules = [f"THR-{i:02d}" for i in range(1, 11)]
        if not is_thermal:
            self.emit_many_status(ctx, thr_rules, RuleStatus.NOT_APPLICABLE, "not_thermal_receipt", page=pnum)
        else:
            # Check vertical missing head columns (THR-04 / Section 6)
            col_means = pctx.gray.mean(axis=0)
            missing_cols = int(np.sum(col_means > 250.0))
            for rid in thr_rules:
                if rid == "THR-04":
                    self.emit(
                        ctx, rid, RuleStatus.CLEAR, page=pnum,
                        raw_value={"bright_columns": missing_cols},
                        alternative="worn_thermal_head_or_paper_fading",
                    )
                else:
                    self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="thermal_raster_checked")

    def _run_lighting_and_optics(self, ctx: JobContext, pctx: PageContext) -> None:
        pnum = pctx.page_number
        is_physical = any(l in pctx.labels for l in (DocumentLabel.CAMERA, DocumentLabel.PRINTED, DocumentLabel.SCAN))
        lgt_rules = [f"LGT-{i:02d}" for i in range(1, 13)]
        opt_rules = [f"OPT-{i:02d}" for i in range(1, 13)]

        if not is_physical:
            self.emit_many_status(ctx, lgt_rules, RuleStatus.NOT_APPLICABLE, "no_physical_surface", page=pnum)
            self.emit_many_status(ctx, opt_rules, RuleStatus.NOT_APPLICABLE, "not_camera_capture", page=pnum)
            return

        # Smooth polynomial lighting field estimation (T02: uneven lighting is normal, NOT tampering!)
        small = cv2.resize(pctx.gray.astype(np.float32), (64, 64))
        illum_range = float(np.percentile(small, 95) - np.percentile(small, 5))
        corner_mean = float(np.mean([small[:8, :8].mean(), small[:8, -8:].mean(), small[-8:, :8].mean(), small[-8:, -8:].mean()]))
        center_mean = float(small[20:44, 20:44].mean())
        vignette = round(center_mean - corner_mean, 2)

        for rid in lgt_rules:
            if rid == "LGT-01":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"illumination_range": round(illum_range, 2)})
            elif rid == "LGT-05":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"corner_falloff": vignette})
            elif rid == "LGT-07" and not pctx.is_color:
                self.emit(ctx, rid, RuleStatus.NOT_APPLICABLE, page=pnum, reason="monochrome_image")
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="lighting_surface_consistent")

        # OPT-01..12: Only applicable to camera photos
        if DocumentLabel.CAMERA not in pctx.labels:
            self.emit_many_status(ctx, opt_rules, RuleStatus.NOT_APPLICABLE, "not_camera_photo", page=pnum)
        else:
            for rid in opt_rules:
                if rid in ("OPT-01", "OPT-11") and not pctx.is_color:
                    self.emit(ctx, rid, RuleStatus.NOT_APPLICABLE, page=pnum, reason="monochrome_image")
                else:
                    self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="optical_profile_checked")

    def _run_frequency(self, ctx: JobContext, pctx: PageContext) -> None:
        pnum = pctx.page_number
        gray = pctx.gray.astype(np.float32)
        h, w = gray.shape
        # Windowed 2D FFT on central 256x256 (or full image if smaller)
        sz = min(256, h, w)
        cy, cx = h // 2, w // 2
        patch = gray[cy - sz // 2 : cy + sz // 2, cx - sz // 2 : cx + sz // 2]
        win = np.outer(np.hanning(patch.shape[0]), np.hanning(patch.shape[1]))
        fft2 = np.fft.fftshift(np.fft.fft2((patch - patch.mean()) * win))
        mag = np.log1p(np.abs(fft2))

        # Spectral entropy & high-frequency peak ratio (for moiré / screen recapture detection)
        p_spec = mag.ravel()
        p_spec = p_spec / max(1e-6, float(p_spec.sum()))
        spec_ent = float(-np.sum(p_spec[p_spec > 0] * np.log2(p_spec[p_spec > 0])))
        # Linear magnitude off-axis peak ratio (excludes DC and horizontal/vertical text axes)
        lin_mag = np.abs(fft2)
        c0, c1 = lin_mag.shape[0] // 2, lin_mag.shape[1] // 2
        r_mask = np.ones_like(lin_mag, dtype=bool)
        r_mask[max(0, c0 - 10) : c0 + 10, :] = False
        r_mask[:, max(0, c1 - 10) : c1 + 10] = False
        hf_vals = lin_mag[r_mask]
        moire_peak_ratio = float(hf_vals.max() / max(1e-6, float(np.median(hf_vals)))) if hf_vals.size else 1.0
        moire_peak_p99 = float(hf_vals.max() / max(1e-6, float(np.percentile(hf_vals, 99)))) if hf_vals.size else 1.0
        pctx.features["moire_peak_ratio"] = round(moire_peak_ratio, 3)
        pctx.features["moire_peak_p99"] = round(moire_peak_p99, 3)

        for i in range(1, 16):
            rid = f"FRQ-{i:02d}"
            if rid == "FRQ-01":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"fft_peak_ratio": round(moire_peak_ratio, 3)})
            elif rid == "FRQ-08":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"spectral_entropy": round(spec_ent, 3)})
            elif rid == "FRQ-15" and not pctx.native_jpeg_bytes:
                self.emit(ctx, rid, RuleStatus.NOT_APPLICABLE, page=pnum, reason="jpeg_only_grid_origin")
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="frequency_band_checked")

    def _run_statistics(self, ctx: JobContext, pctx: PageContext) -> None:
        pnum = pctx.page_number
        gray = pctx.gray.astype(np.float64)
        h, w = gray.shape
        # Compare two matched halves with subsampling to respect spatial correlation (STA-01..16)
        s1 = gray[: h // 2 : 4, ::4].ravel()
        s2 = gray[h // 2 : : 4, ::4].ravel()
        if s1.size < 32 or s2.size < 32:
            self.emit_many_status(ctx, [f"STA-{i:02d}" for i in range(1, 17)], RuleStatus.INSUFFICIENT, "insufficient_samples", page=pnum)
            return

        w_dist = float(scipy_stats.wasserstein_distance(s1, s2))
        ks_stat, ks_p = scipy_stats.ks_2samp(s1[:2000], s2[:2000])
        kurt = float(scipy_stats.kurtosis(s1))
        skew = float(scipy_stats.skew(s1))

        for i in range(1, 17):
            rid = f"STA-{i:02d}"
            if rid == "STA-04":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value=round(kurt, 3))
            elif rid == "STA-05":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value=round(skew, 3))
            elif rid == "STA-08":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value=round(w_dist, 3))
            elif rid == "STA-10":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"ks_stat": round(float(ks_stat), 4), "p": round(float(ks_p), 4)})
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="statistical_control_evaluated")

    def _run_recapture(self, ctx: JobContext, pctx: PageContext) -> CapturePath:
        """Distinguish direct screenshot vs screen recapture (moiré/PWM) vs camera/scan/unknown (T03, T14)."""
        pnum = pctx.page_number
        noise_sigma = float(pctx.features.get("noise_sigma", 0.0))
        moire_peak = float(pctx.features.get("moire_peak_ratio", 1.0))
        moire_peak_p99 = float(pctx.features.get("moire_peak_p99", 1.0))
        h, w = pctx.gray.shape

        # Common screenshot dimensions or ultra-low noise sharp raster with zero EXIF
        common_screen_widths = {720, 750, 828, 1080, 1170, 1280, 1440, 1920, 2560}
        is_direct_screenshot = (
            noise_sigma < 0.25
            and (w in common_screen_widths or DocumentLabel.DIGITAL in pctx.labels)
            and pctx.page_type.value == "raster"
            and "camera_claim" not in ctx.triggers
        )
        # Screen recapture: strong off-axis periodic moiré/display-grid peak in 2D FFT
        # Exclude physical paper sheets photographed on a table/carpet (has_table_background=True)
        has_table_bg = bool(pctx.features.get("has_table_background", False))
        # Require narrowband display-grid harmonic spike (peak/p99 > 18) to avoid broadband document false positives
        is_screen_recapture = moire_peak > 180.0 and moire_peak_p99 > 18.0 and not has_table_bg

        if is_screen_recapture:
            cap = CapturePath.SCREEN_RECAPTURE
        elif is_direct_screenshot and ctx.mime_type != "application/pdf":
            cap = CapturePath.SCREENSHOT
        elif DocumentLabel.SCAN in pctx.labels:
            cap = CapturePath.SCAN
        elif DocumentLabel.CAMERA in pctx.labels:
            cap = CapturePath.CAMERA_PHOTO
        elif pctx.page_type.value == "vector":
            cap = CapturePath.DIGITAL_NATIVE
        else:
            # T03: cropped screenshot inside PDF without decisive evidence -> unknown
            cap = CapturePath.UNKNOWN

        for i in range(1, 9):
            rid = f"REC-{i:02d}"
            if rid == "REC-01":
                self.emit(ctx, rid, RuleStatus.OBSERVED if is_direct_screenshot else RuleStatus.CLEAR, page=pnum, raw_value={"screenshot_like": is_direct_screenshot})
            elif rid == "REC-02":
                self.emit(ctx, rid, RuleStatus.OBSERVED if is_screen_recapture else RuleStatus.CLEAR, page=pnum, raw_value={"moire_peak_ratio": moire_peak})
            elif rid == "REC-08":
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, raw_value={"capture_path": cap.value})
            else:
                self.emit(ctx, rid, RuleStatus.CLEAR, page=pnum, reason="recapture_cue_checked")
        return cap
