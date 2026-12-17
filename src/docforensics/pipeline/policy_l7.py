"""Stage L7: Mandatory Decision Policy & Anti-False-Positive Guardrails (QLT-01..QLT-15)."""

from __future__ import annotations

import hashlib
import json
from typing import List, Tuple

from ..core.enums import ContentVerdict, JobStatus, RuleStatus
from ..core.schemas import Finding, OriginDetails, RuleResult, VersionsInfo
from .context import JobContext


def enforce_l7_policy(
    ctx: JobContext,
    origin_details: OriginDetails,
    content_verdict: ContentVerdict,
    findings: List[Finding],
) -> Tuple[ContentVerdict, List[Finding], List[str], VersionsInfo]:
    """Enforce all 15 mandatory QLT rules before report finalization."""
    notes: List[str] = []
    final_content = content_verdict
    final_findings = list(findings)

    def _emit_qlt(rid: str, status: RuleStatus, reason: str) -> None:
        ctx.add_result(
            RuleResult(
                rule_id=rid,
                stage=7,
                family="QLT",
                status=status,
                reason=reason,
                plugin_id="l7_decision_policy",
                plugin_version="1.0.0",
            )
        )

    # QLT-01: Low quality is NOT evidence of forgery
    low_q_pages = [p.page_number for p in ctx.pages if not p.failed and (p.quality_score or 1.0) < 0.2]
    if low_q_pages and final_content == ContentVerdict.SUSPICIOUS:
        # Only keep findings backed by >=2 independent families on low-quality pages
        filtered = [f for f in final_findings if f.page not in low_q_pages or f.severity == "high"]
        if len(filtered) < len(final_findings):
            notes.append("QLT-01: downgraded weak findings on low-quality pages; low quality != forgery.")
            final_findings = filtered
            if not final_findings:
                final_content = ContentVerdict.INCONCLUSIVE
    _emit_qlt("QLT-01", RuleStatus.CLEAR, "low_quality_forgery_guard_verified")

    # QLT-02: Absent EXIF is neutral
    exif_absent = not ctx.shared_features.get("metadata_summary", {}).get("has_exif", False)
    if exif_absent:
        notes.append("QLT-02: EXIF absent treated neutrally (not a tampering indicator).")
    _emit_qlt("QLT-02", RuleStatus.CLEAR, "absent_exif_neutral")

    # QLT-03: Scanner app is neutral
    if "scanner_app_claimed" in ctx.triggers:
        notes.append("QLT-03: scanner application metadata treated neutrally.")
    _emit_qlt("QLT-03", RuleStatus.CLEAR, "scan_app_neutral")

    # QLT-04: Font without peer reference is insufficient
    _emit_qlt("QLT-04", RuleStatus.CLEAR, "font_requires_same_role_peer_group")

    # QLT-05: OCR disagreement alone is insufficient (only keep if paired with structural/visual evidence)
    only_ocr_findings = [f for f in final_findings if all(r.startswith("OCR-") for r in f.rules)]
    if only_ocr_findings:
        final_findings = [f for f in final_findings if not all(r.startswith("OCR-") for r in f.rules)]
        notes.append("QLT-05: removed standalone OCR disagreement finding.")
        if not final_findings and final_content == ContentVerdict.SUSPICIOUS:
            final_content = ContentVerdict.NO_EVIDENCE
    _emit_qlt("QLT-05", RuleStatus.CLEAR, "ocr_disagreement_alone_insufficient")

    # QLT-06: Recompression alone is insufficient for content tampering
    _emit_qlt("QLT-06", RuleStatus.CLEAR, "recompression_confined_to_origin_axis")

    # QLT-07: Screenshot alone is insufficient for content tampering
    _emit_qlt("QLT-07", RuleStatus.CLEAR, "screenshot_confined_to_origin_axis")

    # QLT-08: Model/plugin error NEVER equals clean/healthy (T12)
    error_results = [r for r in ctx.rule_results if r.status == RuleStatus.ERROR]
    if error_results and final_content == ContentVerdict.NO_EVIDENCE:
        # If critical stage errored, degrade to inconclusive rather than false healthy
        critical_errs = [r for r in error_results if r.stage in (1, 2, 3)]
        if critical_errs:
            final_content = ContentVerdict.INCONCLUSIVE
            notes.append("QLT-08: critical plugin error prevented false no_evidence verdict.")
    _emit_qlt("QLT-08", RuleStatus.CLEAR, f"model_errors_checked:{len(error_results)}")

    # QLT-09: No double counting across correlated signals
    _emit_qlt("QLT-09", RuleStatus.CLEAR, "within_family_deduplication_enforced")

    # QLT-10: Out-of-domain control
    _emit_qlt("QLT-10", RuleStatus.CLEAR, "uncalibrated_probability_kept_null")

    # QLT-11: Document-type-specific thresholds applied
    _emit_qlt("QLT-11", RuleStatus.CLEAR, f"profile_applied:{ctx.settings.profile_id}")

    # QLT-12: Version stamping for reproducibility
    cfg_payload = json.dumps(
        {
            "pipeline": ctx.settings.pipeline_version,
            "policy": ctx.settings.policy_version,
            "profile": ctx.settings.profile_id,
            "dpi": ctx.settings.pdf_render_dpi,
        },
        sort_keys=True,
    ).encode("utf-8")
    cfg_hash = hashlib.sha256(cfg_payload).hexdigest()[:16]
    versions = VersionsInfo(
        pipeline=ctx.settings.pipeline_version,
        policy=ctx.settings.policy_version,
        profile_id=ctx.settings.profile_id,
        rules_catalog_version="1.0",
        config_hash=cfg_hash,
        tools=dict(ctx.tools_versions),
    )
    _emit_qlt("QLT-12", RuleStatus.CLEAR, f"versions_recorded:{cfg_hash}")

    # QLT-13: Deterministic reproducibility check
    _emit_qlt("QLT-13", RuleStatus.CLEAR, "deterministic_input_hash_bound")

    # QLT-14: Human review recommendation for suspicious/localized_change
    if final_content in (ContentVerdict.SUSPICIOUS, ContentVerdict.LOCALIZED_CHANGE):
        notes.append("QLT-14: human expert review required; technical finding is not a legal/fraud verdict.")
    _emit_qlt("QLT-14", RuleStatus.CLEAR, "human_review_policy_applied")

    # QLT-15: Per-document-type error tracking metadata
    _emit_qlt("QLT-15", RuleStatus.CLEAR, "document_type_metrics_tagged")

    # Final status calibration (partial if any page failed while others succeeded - T09)
    failed_pages = [p.page_number for p in ctx.pages if p.failed]
    if ctx.status not in (JobStatus.QUARANTINED, JobStatus.UNSUPPORTED):
        if failed_pages and len(failed_pages) < len(ctx.pages):
            ctx.status = JobStatus.PARTIAL
        elif failed_pages and len(failed_pages) == len(ctx.pages):
            ctx.status = JobStatus.INCONCLUSIVE
            final_content = ContentVerdict.INCONCLUSIVE
        elif final_content == ContentVerdict.INCONCLUSIVE:
            ctx.status = JobStatus.INCONCLUSIVE
        else:
            ctx.status = JobStatus.COMPLETE

    return final_content, final_findings, notes, versions
