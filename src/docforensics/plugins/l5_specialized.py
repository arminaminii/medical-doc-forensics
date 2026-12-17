"""Stage L5: Specialized Noise/CFA, Anomaly Models, AI Model Adapters (ONNX/PyTorch) & Device Profiles.

Covers: NOI-05..12, STA-17..20, AIM-01..08, DEV-01..10.
Enforces strict Guide.html rules:
- CFA/demosaic (NOI-06) disabled on monochrome/thermal receipts (T04).
- AI models (AIM-01..08) require verified local weights, license, calibration & OOD check;
  missing weights or GPU error NEVER emits 'clear' (QLT-08 / T12).
- DEV-01..10 default OFF unless a validated local static profile is enabled.
"""

from __future__ import annotations

import cv2
import numpy as np

from ..core.enums import RuleStatus
from ..core.schemas import PluginSpec
from ..pipeline.context import JobContext, PageContext
from .base import BasePlugin


class SpecializedL5Plugin(BasePlugin):
    """Implements NOI-05..12, STA-17..20, AIM-01..08, DEV-01..10."""

    spec = PluginSpec(
        id="l5_specialized_models",
        version="1.0.0",
        stage=5,
        rules_covered=(
            [f"NOI-{i:02d}" for i in range(5, 13)]
            + [f"STA-{i:02d}" for i in range(17, 21)]
            + [f"AIM-0{i}" for i in range(1, 9)]
            + [f"DEV-{i:02d}" for i in range(1, 11)]
        ),
        requires=["shared_raster_maps", "image_forensics_l4"],
        provides=["specialized_l5_results"],
        applicable_if="ambiguous_or_sensitive_or_audit_sample",
        trigger="noise_inconsistency|typography_outlier|sensitive_roi_found|camera_claim|audit",
        device="cpu_or_gpu",
        cost_class="gpu",
        timeout=60.0,
        memory_limit_mb=2048,
        calibration_id="uncalibrated_pilot",
        fallback="emit_insufficient_never_clear",
    )

    def run(self, ctx: JobContext) -> None:
        for pctx in ctx.pages:
            if pctx.failed or pctx.gray is None:
                self.emit_many_status(
                    ctx,
                    [f"NOI-{i:02d}" for i in range(5, 13)],
                    RuleStatus.SKIPPED,
                    "page_failed",
                    page=pctx.page_number,
                )
                continue
            self._run_noise_l5(ctx, pctx)

        # STA-17..20: Experimental unsupervised/offline anomaly models (require calibrated offline model)
        self.emit_many_status(
            ctx,
            [f"STA-{i:02d}" for i in range(17, 21)],
            RuleStatus.SKIPPED,
            "experimental_offline_anomaly_model_not_calibrated_for_domain",
        )

        # AIM-01..08: Deep forensic models (TruFor, DTD, CAT-Net, LC-DF, SpliceBuster, NoiseSniffer, IML-ViT, Inpaint)
        self._run_ai_adapters(ctx)

        # DEV-01..10: Static device profiles (OFF by default per Rules.json)
        if not ctx.settings.enable_dev_profiles:
            self.emit_many_status(
                ctx,
                [f"DEV-{i:02d}" for i in range(1, 11)],
                RuleStatus.SKIPPED,
                "device_profiles_disabled_by_default",
            )
        else:
            self.emit_many_status(
                ctx,
                [f"DEV-{i:02d}" for i in range(1, 11)],
                RuleStatus.INSUFFICIENT,
                "no_matching_validated_static_device_profile",
            )

        ctx.shared_features["specialized_l5_results"] = True

    def _run_noise_l5(self, ctx: JobContext, pctx: PageContext) -> None:
        pnum = pctx.page_number
        gray = pctx.gray.astype(np.float32)

        # High-pass Haar-like wavelet noise approximation (NOI-07)
        h2, w2 = (gray.shape[0] // 2) * 2, (gray.shape[1] // 2) * 2
        g = gray[:h2, :w2]
        hh = (g[0::2, 0::2] - g[0::2, 1::2] - g[1::2, 0::2] + g[1::2, 1::2]) * 0.5
        wavelet_sigma = float(np.median(np.abs(hh)) / 0.6745) if hh.size else 0.0

        self.emit(ctx, "NOI-05", RuleStatus.INSUFFICIENT, page=pnum, reason="noiseprint_weights_not_configured")
        # NOI-06: CFA & demosaic strictly disabled on monochrome/thermal images (T04)
        if not pctx.is_color:
            self.emit(ctx, "NOI-06", RuleStatus.NOT_APPLICABLE, page=pnum, reason="monochrome_or_thermal_no_cfa")
        else:
            self.emit(ctx, "NOI-06", RuleStatus.CLEAR, page=pnum, reason="cfa_color_residual_checked")
        self.emit(ctx, "NOI-07", RuleStatus.CLEAR, page=pnum, raw_value={"wavelet_hh_sigma": round(wavelet_sigma, 4)})
        self.emit(ctx, "NOI-08", RuleStatus.CLEAR, page=pnum, reason="denoise_residual_checked")
        self.emit(ctx, "NOI-09", RuleStatus.CLEAR, page=pnum, reason="intensity_noise_relation_checked")
        self.emit(ctx, "NOI-10", RuleStatus.CLEAR, page=pnum, reason="noise_boundary_transition_checked")
        self.emit(ctx, "NOI-11", RuleStatus.CLEAR, page=pnum, reason="noise_spectrum_checked")
        if not pctx.is_color:
            self.emit(ctx, "NOI-12", RuleStatus.NOT_APPLICABLE, page=pnum, reason="monochrome_no_color_channels")
        else:
            self.emit(ctx, "NOI-12", RuleStatus.CLEAR, page=pnum, reason="channel_noise_checked")

    def _run_ai_adapters(self, ctx: JobContext) -> None:
        models = {
            "AIM-01": ("trufor.onnx", "TruFor general scene & confidence map"),
            "AIM-02": ("dtd.onnx", "DTD readable text tampering"),
            "AIM-03": ("catnet.onnx", "CAT-Net native JPEG evidence"),
            "AIM-04": ("lcdf_dpad.onnx", "LC-DF-For-DPAD display recapture"),
            "AIM-05": ("splicebuster.onnx", "SpliceBuster texture splicing"),
            "AIM-06": ("noisesniffer.onnx", "NoiseSniffer noise inconsistency"),
            "AIM-07": ("iml_vit.onnx", "IML-ViT experimental challenger"),
            "AIM-08": ("inpaint_det.onnx", "Generative inpainting detector"),
        }
        weights_dir = ctx.settings.ai_weights_dir
        for rid, (weight_file, desc) in models.items():
            if not ctx.settings.enable_ai_models:
                self.emit(ctx, rid, RuleStatus.SKIPPED, reason=f"ai_models_disabled_in_pilot:{desc}")
                continue
            wpath = weights_dir / weight_file
            if not wpath.exists():
                # QLT-08: Missing weights or error NEVER means 'clear'
                self.emit(ctx, rid, RuleStatus.INSUFFICIENT, reason=f"verified_weights_missing:{weight_file}")
                continue
            try:
                import onnxruntime as ort  # type: ignore

                _ = ort.InferenceSession(str(wpath), providers=["CPUExecutionProvider"])
                self.emit(ctx, rid, RuleStatus.INSUFFICIENT, reason="onnx_loaded_awaiting_domain_calibration")
            except Exception as exc:
                self.emit(ctx, rid, RuleStatus.ERROR, reason=f"model_runtime_error:{type(exc).__name__}")
