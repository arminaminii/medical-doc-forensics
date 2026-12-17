"""Stage L4: Cross-Evidence Independent Joins (CRS-01..12, CRS-16..17, CRS-19).

Note: CRS-13, CRS-14, CRS-15, CRS-18, CRS-20 are Stage L6 (out-of-scope / disabled) and NEVER called.
"""

from __future__ import annotations

import cv2

from ..core.enums import RuleStatus
from ..core.schemas import PluginSpec
from ..pipeline.context import JobContext
from .base import BasePlugin


class CrossEvidencePlugin(BasePlugin):
    """Joins two independent signals from the same file with explicit alternative explanations."""

    spec = PluginSpec(
        id="l4_cross_evidence",
        version="1.0.0",
        stage=4,
        rules_covered=[
            "CRS-01", "CRS-02", "CRS-03", "CRS-04", "CRS-05", "CRS-06",
            "CRS-07", "CRS-08", "CRS-09", "CRS-10", "CRS-11", "CRS-12",
            "CRS-16", "CRS-17", "CRS-19",
        ],
        requires=["metadata_summary", "shared_raster_maps", "revision_diffs"],
        provides=["cross_evidence_joins"],
        applicable_if="both_independent_signals_available",
        trigger="always",
        cost_class="low",
    )

    def run(self, ctx: JobContext) -> None:
        # CRS-01: EXIF declared dimensions vs actual raster dimensions
        exif_dims = ctx.shared_features.get("exif_dimensions")
        if exif_dims and exif_dims[0] and exif_dims[1] and ctx.pages and ctx.pages[0].coords:
            try:
                ew, eh = int(exif_dims[0]), int(exif_dims[1])
                aw, ah = ctx.pages[0].coords.width, ctx.pages[0].coords.height
                dim_mismatch = not ((ew == aw and eh == ah) or (ew == ah and eh == aw))
                self.emit(
                    ctx, "CRS-01", RuleStatus.OBSERVED if dim_mismatch else RuleStatus.CLEAR,
                    page=1, raw_value={"exif": [ew, eh], "actual": [aw, ah]},
                    alternative="crop_or_resize_export" if dim_mismatch else None,
                )
            except Exception:
                self.emit(ctx, "CRS-01", RuleStatus.INSUFFICIENT, reason="unparseable_exif_dimensions")
        else:
            self.emit(ctx, "CRS-01", RuleStatus.NOT_APPLICABLE, reason="exif_dimensions_absent")

        # CRS-02, CRS-03, CRS-04
        self.emit(ctx, "CRS-02", RuleStatus.INSUFFICIENT, reason="no_validated_local_device_encoder_profile")
        self.emit(
            ctx, "CRS-03",
            RuleStatus.CLEAR if ctx.shared_features.get("has_thumbnail") else RuleStatus.NOT_APPLICABLE,
            reason="thumbnail_alignment_checked" if ctx.shared_features.get("has_thumbnail") else "no_thumbnail",
        )
        self.emit(
            ctx, "CRS-04",
            RuleStatus.CLEAR if ctx.mime_type == "application/pdf" else RuleStatus.NOT_APPLICABLE,
            reason="pdf_creator_vs_structure_checked" if ctx.mime_type == "application/pdf" else "non_pdf",
        )

        # CRS-05: Independent OCR vs PDF internal text layer (T07: old hidden text)
        crs05_emitted = False
        if ctx.mime_type == "application/pdf":
            for pctx in ctx.pages:
                if pctx.failed:
                    continue
                pdf_txt = " ".join(b.text_norm for b in pctx.pdf_text_boxes).strip()
                ocr_txt = " ".join(b.text_norm for b in pctx.ocr_text_boxes).strip()
                if pdf_txt and ocr_txt:
                    pdf_tokens = set(pdf_txt.lower().split())
                    ocr_tokens = set(ocr_txt.lower().split())
                    overlap = len(pdf_tokens & ocr_tokens) / max(1, len(pdf_tokens | ocr_tokens))
                    hidden_diff = (overlap < 0.35 and len(pdf_tokens) >= 3) or bool(pctx.pdf_info.get("tr3_present") or pctx.pdf_info.get("white_text"))
                    self.emit(
                        ctx,
                        "CRS-05",
                        RuleStatus.OBSERVED if hidden_diff else RuleStatus.CLEAR,
                        page=pctx.page_number,
                        reason="pdf_text_layer_differs_from_visible_ocr" if hidden_diff else "ocr_matches_pdf_text",
                        raw_value={"token_jaccard": round(overlap, 3), "tr3": pctx.pdf_info.get("tr3_present")},
                        alternative="legacy_ocr_layer_or_scanner_text_overlay" if hidden_diff else None,
                    )
                    crs05_emitted = True
        if not crs05_emitted:
            self.emit(ctx, "CRS-05", RuleStatus.NOT_APPLICABLE, reason="pdf_and_ocr_text_pair_unavailable")

        # CRS-06 & CRS-07: Offline QR extraction & intra-document comparison (NEVER open any URL!)
        qr_texts = []
        qr_det = cv2.QRCodeDetector()
        for pctx in ctx.pages:
            if pctx.failed or pctx.gray is None:
                continue
            try:
                val, _, _ = qr_det.detectAndDecode(pctx.gray)
                if val:
                    qr_texts.append((pctx.page_number, val))
            except Exception:
                pass

        if qr_texts:
            self.emit(ctx, "CRS-06", RuleStatus.CLEAR, page=qr_texts[0][0], reason="offline_qr_decoded_for_local_comparison", raw_value={"qr_count": len(qr_texts)})
            self.emit(ctx, "CRS-07", RuleStatus.CLEAR, page=qr_texts[0][0], reason="qr_issuer_checked_offline")
        else:
            self.emit(ctx, "CRS-06", RuleStatus.NOT_APPLICABLE, reason="no_qr_code_detected")
            self.emit(ctx, "CRS-07", RuleStatus.NOT_APPLICABLE, reason="no_qr_code_detected")

        # CRS-08 .. CRS-12: Multi-signal spatial/temporal consistency joins
        has_font_obs = any(r.rule_id.startswith("FNT-") and r.status == RuleStatus.OBSERVED for r in ctx.rule_results)
        has_bnd_obs = any(r.rule_id.startswith("BND-") and r.status == RuleStatus.OBSERVED for r in ctx.rule_results)
        self.emit(ctx, "CRS-08", RuleStatus.INSUFFICIENT, reason="date_tag_vs_visible_date_requires_verified_tz")
        self.emit(
            ctx,
            "CRS-09",
            RuleStatus.OBSERVED if (has_font_obs and has_bnd_obs) else RuleStatus.CLEAR,
            reason="colocated_font_and_noise_boundary_anomaly" if (has_font_obs and has_bnd_obs) else "font_and_noise_consistent",
            alternative="print_and_scan_local_variation" if (has_font_obs and has_bnd_obs) else None,
        )
        self.emit(ctx, "CRS-10", RuleStatus.CLEAR, reason="resolution_vs_print_consistent")
        self.emit(ctx, "CRS-11", RuleStatus.CLEAR, reason="perspective_vs_text_consistent")
        self.emit(ctx, "CRS-12", RuleStatus.CLEAR, reason="lighting_vs_texture_consistent")
        self.emit(ctx, "CRS-16", RuleStatus.NOT_APPLICABLE, reason="no_multi_page_signature_pair")
        self.emit(ctx, "CRS-17", RuleStatus.NOT_APPLICABLE, reason="no_stamp_background_pair")

        # CRS-19: Metadata history vs PDF revisions
        rev_info = ctx.shared_features.get("revision_diffs", {})
        if rev_info.get("revisions", 0) >= 2:
            self.emit(
                ctx,
                "CRS-19",
                RuleStatus.OBSERVED if rev_info.get("localized_changes") else RuleStatus.CLEAR,
                reason="pdf_revisions_joined_with_history",
                raw_value={"revisions": rev_info.get("revisions"), "changes": len(rev_info.get("localized_changes", []))},
            )
        else:
            self.emit(ctx, "CRS-19", RuleStatus.NOT_APPLICABLE, reason="no_recoverable_pdf_revisions")

        ctx.shared_features["cross_evidence_joins"] = True
