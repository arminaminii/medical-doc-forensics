"""Staged L0-L7 Forensic Funnel Orchestrator with DAG validation and per-page fault isolation."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Dict, List, Optional

from ..config import Settings
from ..core.dag import PluginDAG
from ..core.enums import (
    AssessabilityVerdict,
    CapturePath,
    ContentVerdict,
    JobStatus,
    OriginVerdict,
    RuleStatus,
)
from ..core.metrics import record_job_metric, record_page_metric, record_stage_duration
from ..core.registry import RuleRegistry
from ..core.schemas import AssessabilityReport, CoverageReport, ForensicReport, PageSummary, VersionsInfo
from ..plugins.base import BasePlugin
from ..plugins.l0_ingestion import IngestionGatePlugin
from ..plugins.l1_metadata import MetadataPlugin
from ..plugins.l1_pdf_structure import PDFStructurePlugin
from ..plugins.l1_provenance import ProvenancePlugin
from ..plugins.l2_jpeg_stream import JpegStreamPlugin
from ..plugins.l2_preprocess_v5 import render_suspicious_only_heatmap
from ..plugins.l2_raster_base import RasterBasePlugin
from ..plugins.l3_ocr import OCRPlugin
from ..plugins.l3_typography import TypographyGeometryPlugin
from ..plugins.l4_binary_pdf_deep import BinaryAndPdfDeepPlugin
from ..plugins.l4_cross_evidence import CrossEvidencePlugin
from ..plugins.l4_image_forensics import ImageForensicsDeepPlugin
from ..plugins.l4_physical_freq_stats import PhysicalFreqStatsPlugin
from ..plugins.l5_specialized import SpecializedL5Plugin
from .aggregator import fuse_evidence
from .calibration import CalibrationModel
from .context import JobContext
from .policy_l7 import enforce_l7_policy


class ForensicOrchestrator:
    """Builds and validates the plugin DAG and executes the L0->L7 forensic funnel."""

    def __init__(self, settings: Settings, registry: Optional[RuleRegistry] = None) -> None:
        self.settings = settings
        self.registry = registry or RuleRegistry(settings.rules_catalog_path)
        self.plugins: Dict[str, BasePlugin] = {}
        self._register_default_plugins()
        self.dag = PluginDAG([p.spec for p in self.plugins.values()])
        cal_path = Path(settings.calibration_model_path) if settings.calibration_model_path else None
        self.calibration = CalibrationModel.load(cal_path)

    def _register_default_plugins(self) -> None:
        plugin_instances: List[BasePlugin] = [
            IngestionGatePlugin(),
            MetadataPlugin(),
            ProvenancePlugin(),
            PDFStructurePlugin(),
            RasterBasePlugin(),
            JpegStreamPlugin(),
            OCRPlugin(),
            TypographyGeometryPlugin(),
            BinaryAndPdfDeepPlugin(),
            ImageForensicsDeepPlugin(),
            PhysicalFreqStatsPlugin(),
            CrossEvidencePlugin(),
            SpecializedL5Plugin(),
        ]
        for pl in plugin_instances:
            self.plugins[pl.spec.id] = pl

    def all_covered_rule_ids(self) -> set[str]:
        covered: set[str] = set()
        for pl in self.plugins.values():
            covered.update(pl.spec.rules_covered)
        # Stage L7 QLT-01..15 are executed in policy_l7.py
        covered.update(f"QLT-{i:02d}" for i in range(1, 16))
        return covered

    def run_job(self, ctx: JobContext) -> ForensicReport:
        """Execute L0->L7 funnel on a JobContext and return a deterministic ForensicReport."""
        # Deterministic audit sampling based on file hash (Section 3 & T13: identical bytes -> identical behavior)
        h_int = int(hashlib.sha256(ctx.raw_bytes).hexdigest()[:8], 16)
        ctx.is_audit_sample = (h_int % 1000) < int(self.settings.audit_sample_rate * 1000)

        # --- Stage L0: Ingestion Security Gate ---
        t0 = time.perf_counter()
        self.plugins["l0_ingestion_gate"].execute(ctx)
        record_stage_duration(0, time.perf_counter() - t0)

        if ctx.status in (JobStatus.QUARANTINED, JobStatus.UNSUPPORTED):
            ctx.add_gate_decision(
                0,
                ctx.status.value,
                executed=["l0_ingestion_gate"],
                skipped=[pid for pid in self.plugins if pid != "l0_ingestion_gate"],
                reason=ctx.error_reason or "failed_l0_gate",
            )
            return self._build_early_rejected_report(ctx)

        ctx.status = JobStatus.PLANNED
        # Backward plan full active DAG (excluding L6, which is never registered)
        target_ids = [
            "l1_metadata",
            "l1_provenance",
            "l1_pdf_structure",
            "l2_raster_base",
            "l2_jpeg_stream",
            "l3_ocr",
            "l3_typography_geometry",
            "l4_binary_pdf_deep",
            "l4_image_forensics",
            "l4_physical_freq_stats",
            "l4_cross_evidence",
            "l5_specialized_models",
        ]
        plan = [pid for pid in self.dag.plan_backward(target_ids) if pid != "l0_ingestion_gate"]
        ctx.status = JobStatus.RUNNING

        # Group execution by stage for stage-level metrics and gating
        by_stage: Dict[int, List[str]] = {}
        for pid in plan:
            by_stage.setdefault(self.plugins[pid].spec.stage, []).append(pid)

        early_exit_triggered = False
        for stage_num in sorted(by_stage.keys()):
            # Fast-Path Early-Exit (Section 3): skip heavy L4/L5 when L0-L2 are completely clean and not audit-sampled
            if (
                stage_num >= 4
                and self.settings.enable_early_exit
                and not ctx.is_audit_sample
                and not early_exit_triggered
            ):
                l1_l2_observed = any(
                    r.stage in (1, 2) and r.status == RuleStatus.OBSERVED for r in ctx.rule_results
                )
                heavy_triggers = ctx.triggers & {
                    "incremental_pdf", "hidden_text", "post_signature_incremental_update",
                    "noise_inconsistency", "resolution_mismatch", "typography_outlier",
                }
                if not l1_l2_observed and not heavy_triggers:
                    early_exit_triggered = True

            if early_exit_triggered and stage_num >= 4:
                skipped_here = list(by_stage[stage_num])
                for pid in skipped_here:
                    self.plugins[pid].emit_many_status(
                        ctx,
                        self.plugins[pid].spec.rules_covered,
                        RuleStatus.SKIPPED,
                        "fast_path_early_exit",
                    )
                ctx.add_gate_decision(
                    stage_num,
                    "skipped_fast_path",
                    executed=[],
                    skipped=skipped_here,
                    reason="fast_path_early_exit_clean_l0_l2",
                )
                continue

            st_start = time.perf_counter()
            executed_here: List[str] = []
            for pid in by_stage[stage_num]:
                self.plugins[pid].execute(ctx)
                executed_here.append(pid)
            record_stage_duration(stage_num, time.perf_counter() - st_start)
            ctx.add_gate_decision(
                stage_num,
                "executed",
                executed=executed_here,
                skipped=[],
                reason=f"stage_L{stage_num}_completed",
            )

        # --- Stage L7: Evidence Fusion & Mandatory Policy ---
        t7 = time.perf_counter()
        origin_details, raw_content, raw_findings = fuse_evidence(ctx)
        final_content, final_findings, policy_notes, versions = enforce_l7_policy(
            ctx, origin_details, raw_content, raw_findings
        )
        record_stage_duration(7, time.perf_counter() - t7)

        # Release heavy per-page float32 buffers after last consumer (Section 10)
        page_summaries: List[PageSummary] = []
        for p in ctx.pages:
            record_page_metric(p.page_type.value, "failed" if p.failed else "ok")
            # v5: Render heatmap strictly inside suspicious finding regions (zero heatmap on clean pages!)
            p_findings = [f for f in final_findings if f.page == p.page_number and f.bbox is not None]
            ela_vis = p.features.pop("_ela_vis", None)
            if p_findings and p.coords:
                hm_bytes = render_suspicious_only_heatmap(p.coords.width, p.coords.height, p_findings, ela_vis=ela_vis)
                if hm_bytes:
                    hm_name = f"page_{p.page_number}_suspicious_heatmap.png"
                    ctx.save_derivative(hm_name, hm_bytes)
                    p.artifacts["suspicious_heatmap"] = hm_name
            else:
                p.artifacts.pop("ela_map", None)
            page_summaries.append(
                PageSummary(
                    page=p.page_number,
                    page_type=p.page_type,
                    width=p.coords.width if p.coords else 0,
                    height=p.coords.height if p.coords else 0,
                    labels=list(p.labels),
                    quality_score=p.quality_score,
                    failed=p.failed,
                    error=p.error,
                    artifacts=dict(p.artifacts),
                    assessability_verdict=str(p.features.get("assessability", {}).get("verdict", "sufficient")),
                    assessability_reasons=list(p.features.get("assessability", {}).get("reasons", [])),
                )
            )
            p.release_heavy_buffers()

        coverage = self._build_coverage(ctx)
        record_job_metric(ctx.status.value, ctx.mime_type)

        # v5: Synthesize independent 3rd Axis (Assessability) across all pages
        p_scores = [float(p.features.get("assessability", {}).get("score", 1.0)) for p in ctx.pages if not p.failed]
        p_reasons = sorted({r for p in ctx.pages for r in p.features.get("assessability", {}).get("reasons", [])})
        min_score = round(min(p_scores), 3) if p_scores else 0.0
        if min_score >= 0.72:
            ass_v, rec_act = AssessabilityVerdict.SUFFICIENT, "accept_for_review"
        elif min_score >= 0.42:
            ass_v, rec_act = AssessabilityVerdict.PARTIAL, "manual_review_or_clearer_copy_if_needed"
        else:
            ass_v, rec_act = AssessabilityVerdict.INSUFFICIENT, "request_separate_high_res_photos"
        assessability = AssessabilityReport(
            verdict=ass_v,
            score=min_score,
            reasons=p_reasons,
            recommended_action=rec_act,
        )

        calibrated_prob = self.calibration.predict_probability(final_findings)
        if calibrated_prob is not None:
            suspicion_percent = round(float(calibrated_prob) * 100.0, 1)
            suspicion_basis = "calibrated_probability"
        elif final_findings:
            sev_map = {"high": 78.0, "moderate": 52.0, "low": 28.0}
            max_sev = max(
                sev_map.get(str(f.severity.value if hasattr(f.severity, "value") else f.severity), 45.0)
                for f in final_findings
            )
            fams = {fam for f in final_findings for fam in (getattr(f, "families", None) or [])}
            bonus = min(12.0, (len(final_findings) - 1) * 4.0) + min(10.0, max(0, len(fams) - 1) * 6.0)
            suspicion_percent = round(min(95.0, max_sev + bonus), 1)
            suspicion_basis = "evidence_index_uncalibrated"
        elif final_content == ContentVerdict.INCONCLUSIVE:
            suspicion_percent = 10.0
            suspicion_basis = "evidence_index_uncalibrated"
        else:
            suspicion_percent = 0.0
            suspicion_basis = "evidence_index_uncalibrated"

        return ForensicReport(
            job_id=ctx.job_id,
            status=ctx.status,
            origin=origin_details.verdict,
            capture_path=origin_details.capture_path,
            content=final_content,
            assessability=assessability,
            shadow_results=list(ctx.shared_features.get("shadow_results", [])),
            probability=calibrated_prob,  # Strictly null unless calibrated
            suspicion_percent=suspicion_percent,
            suspicion_basis=suspicion_basis,
            sha256=ctx.sha256,
            mime_type=ctx.mime_type,
            byte_length=ctx.byte_length,
            received_at=ctx.received_at,
            findings=final_findings,
            origin_details=origin_details,
            pages=page_summaries,
            coverage=coverage,
            policy_notes=policy_notes,
            gate_decisions=ctx.gate_decisions,
            versions=versions,
            rule_results=ctx.rule_results,
        )

    def _build_coverage(self, ctx: JobContext) -> CoverageReport:
        failed_pages = [p.page_number for p in ctx.pages if p.failed]
        skipped_families = sorted(
            {r.family for r in ctx.rule_results if r.status == RuleStatus.SKIPPED}
        )
        # Always list L6 disabled PRNU/business rules explicitly as skipped/disabled
        skipped_display = ["PRNU"] + [f for f in skipped_families if f != "NOI"]
        return CoverageReport(
            pages=len(ctx.pages),
            failed=failed_pages,
            skipped=skipped_display,
            executed_rules=len(ctx.rule_results),
            observed_rules=sum(1 for r in ctx.rule_results if r.status == RuleStatus.OBSERVED),
            clear_rules=sum(1 for r in ctx.rule_results if r.status == RuleStatus.CLEAR),
            insufficient_rules=sum(1 for r in ctx.rule_results if r.status == RuleStatus.INSUFFICIENT),
            not_applicable_rules=sum(1 for r in ctx.rule_results if r.status == RuleStatus.NOT_APPLICABLE),
            error_rules=sum(1 for r in ctx.rule_results if r.status == RuleStatus.ERROR),
            disabled_l6_rules=len(self.registry.disabled_l6_rules()),
        )

    def _build_early_rejected_report(self, ctx: JobContext) -> ForensicReport:
        record_job_metric(ctx.status.value, ctx.mime_type)
        return ForensicReport(
            job_id=ctx.job_id,
            status=ctx.status,
            origin=OriginVerdict.UNKNOWN,
            capture_path=CapturePath.UNKNOWN,
            content=ContentVerdict.INCONCLUSIVE,
            probability=None,
            sha256=ctx.sha256,
            mime_type=ctx.mime_type,
            byte_length=ctx.byte_length,
            received_at=ctx.received_at,
            findings=[],
            coverage=self._build_coverage(ctx),
            policy_notes=[f"Stopped at L0 security gate: {ctx.error_reason}"],
            gate_decisions=ctx.gate_decisions,
            versions=VersionsInfo(
                pipeline=self.settings.pipeline_version,
                policy=self.settings.policy_version,
                profile_id=self.settings.profile_id,
            ),
            rule_results=ctx.rule_results,
        )
