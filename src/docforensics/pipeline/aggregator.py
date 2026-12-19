"""Evidence Aggregator & Two-Axis Verdict Synthesis (Section 1 & Section 8)."""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Tuple

from ..core.coordinates import CoordinateSpace
from ..core.enums import (
    CapturePath,
    ContentVerdict,
    DocumentLabel,
    OriginVerdict,
    RuleStatus,
)
from ..core.schemas import Finding, OriginDetails, RuleResult
from .context import JobContext


# Rules that only speak to origin/processing, NEVER content tampering by themselves (QLT-02, 03, 06, 07)
_ORIGIN_ONLY_RULES = {
    "MET-05", "MET-12", "MET-13", "MET-14",
    "JPG-03", "JPG-04", "JPG-06", "RES-07", "REC-01", "REC-02",
    "PDF-01", "PDF-14", "ING-02",
}

# Rules that represent strong localized content evidence
_LOCALIZED_CONTENT_RULES = {
    "REV-05", "PDF-12", "PDF-13", "CRS-05", "FNT-04", "FNT-14",
    "BND-07",
    "FAR-09",
    "FAR-11",
    "CRS-08",
    "CRS-12",
    "CRS-11", "CRS-06", "SIG-01", "CPM-08", "CPM-02", "BND-09", "ERP-03", "BND-10", "ERP-08", "CPM-12", "CRS-09", "RND-03", "BIN-05",
}


def fuse_evidence(ctx: JobContext) -> Tuple[OriginDetails, ContentVerdict, List[Finding]]:
    """Fuse rule results into independent OriginDetails, ContentVerdict, and deduplicated Findings."""
    # --- Axis 1: Origin & Capture Path ---
    recap_votes: List[str] = ctx.shared_features.get("recapture_assessment", [])
    capture_path = CapturePath.UNKNOWN
    for candidate in (
        CapturePath.SCREEN_RECAPTURE.value,
        CapturePath.SCREENSHOT.value,
        CapturePath.SCAN.value,
        CapturePath.CAMERA_PHOTO.value,
        CapturePath.DIGITAL_NATIVE.value,
    ):
        if candidate in recap_votes:
            capture_path = CapturePath(candidate)
            break

    claimed_sw = ctx.shared_features.get("claimed_software")
    claimed_dev = ctx.shared_features.get("claimed_device")
    recompressed = "jpeg_recompressed" in ctx.triggers
    rescaled = any(r.rule_id == "RES-07" and r.status == RuleStatus.OBSERVED for r in ctx.rule_results)

    has_verified_prov = bool(ctx.provenance.get("verified_capture"))
    has_processing_cue = bool(
        recompressed
        or rescaled
        or "editing_software_claimed" in ctx.triggers
        or "scanner_app_claimed" in ctx.triggers
        or ctx.pdf_doc_info.get("incremental")
        or capture_path in (CapturePath.SCREENSHOT, CapturePath.SCAN, CapturePath.SCREEN_RECAPTURE)
        or any(r.rule_id in ("MET-12", "MET-13") and r.status == RuleStatus.OBSERVED for r in ctx.rule_results)
    )
    has_camera_consistency = bool(
        "camera_claim" in ctx.triggers
        and capture_path == CapturePath.CAMERA_PHOTO
        and not has_processing_cue
    )

    if has_verified_prov:
        origin_verdict = OriginVerdict.VERIFIED_CAPTURE
    elif has_processing_cue:
        origin_verdict = OriginVerdict.PROCESSED
    elif has_camera_consistency:
        origin_verdict = OriginVerdict.CONSISTENT_WITH_CAPTURE
    else:
        origin_verdict = OriginVerdict.UNKNOWN

    origin_details = OriginDetails(
        verdict=origin_verdict,
        capture_path=capture_path,
        claimed_software=str(claimed_sw) if claimed_sw else None,
        claimed_device=str(claimed_dev) if claimed_dev else None,
        recompressed=recompressed,
        rescaled=rescaled,
        history=list(ctx.history_events),
    )

    # --- Axis 2: Content Findings (no averaging across pages; dedup within family) ---
    observed_content: List[RuleResult] = [
        r
        for r in ctx.rule_results
        if r.status == RuleStatus.OBSERVED
        and r.rule_id in _LOCALIZED_CONTENT_RULES
        and r.rule_id not in _ORIGIN_ONLY_RULES
    ]

    # Cluster colocated findings on each page (Section 8: merge correlated signals, keep independent families)
    findings: List[Finding] = []
    by_page: Dict[int, List[RuleResult]] = defaultdict(list)
    for r in observed_content:
        by_page[r.page or 1].append(r)

    has_reproducible_revision_change = False

    for pnum, items in sorted(by_page.items()):
        p_obj = next((p for p in ctx.pages if p.page_number == pnum), None)
        size = [p_obj.coords.width, p_obj.coords.height] if (p_obj and p_obj.coords) else [0, 0]

        # Group by spatial overlap (IoU > 0.15) or same page-level finding
        clusters: List[List[RuleResult]] = []
        for item in items:
            placed = False
            if item.bbox is not None:
                for cl in clusters:
                    ref_bbox = next((c.bbox for c in cl if c.bbox is not None), None)
                    if ref_bbox is not None and CoordinateSpace.bbox_iou(item.bbox, ref_bbox) > 0.15:
                        cl.append(item)
                        placed = True
                        break
            if not placed:
                clusters.append([item])

        for cl in clusters:
            # Deduplicate rule IDs and count independent families (QLT-09)
            rule_ids = sorted({c.rule_id for c in cl})
            families = {c.family for c in cl}
            bboxes = [c.bbox for c in cl if c.bbox is not None]
            if bboxes:
                bbox = [
                    min(b[0] for b in bboxes),
                    min(b[1] for b in bboxes),
                    max(b[2] for b in bboxes),
                    max(b[3] for b in bboxes),
                ]
            else:
                bbox = [0, 0, size[0], size[1]]

            # Check if this is a reproducible PDF incremental revision content change (not annotation-only!)
            rev_hit = next((c for c in cl if c.rule_id == "REV-05"), None)
            is_annot_only = bool(rev_hit and "permitted_annotation" in rev_hit.reason)
            if rev_hit and not is_annot_only:
                has_reproducible_revision_change = True

            if is_annot_only and len(families) == 1:
                # T06: Permitted post-signature annotation -> record neutrally, do not elevate to tampering
                continue

            severity = "high" if (rev_hit and not is_annot_only) or len(families) >= 2 else "moderate"
            alt = next((c.alternative for c in cl if c.alternative), "print_or_scan_variation")
            ev_refs = [c.evidence_ref for c in cl if c.evidence_ref]
            field_name = _infer_field_from_bbox(p_obj, tuple(bbox)) if (p_obj and bboxes) else "page_region"

            findings.append(
                Finding(
                    page=pnum,
                    space="original_px",
                    size=size,
                    bbox=bbox,
                    field=field_name,
                    rules=rule_ids,
                    severity=severity,
                    summary=f"Observed {len(rule_ids)} signal(s) across {len(families)} independent family(ies).",
                    alternative=alt,
                    evidence_refs=ev_refs,
                )
            )

    # Determine ContentVerdict (Section 1)
    healthy_pages = [p for p in ctx.pages if not p.failed]
    if not healthy_pages:
        content_verdict = ContentVerdict.INCONCLUSIVE
    elif has_reproducible_revision_change:
        content_verdict = ContentVerdict.LOCALIZED_CHANGE
    elif findings:
        content_verdict = ContentVerdict.SUSPICIOUS
    else:
        # Check coverage sufficiency
        low_quality_all = all((p.quality_score or 0.0) < 0.15 for p in healthy_pages)
        if low_quality_all:
            content_verdict = ContentVerdict.INCONCLUSIVE
        else:
            content_verdict = ContentVerdict.NO_EVIDENCE

    return origin_details, content_verdict, findings


def _infer_field_from_bbox(p_obj, bbox: Tuple[int, int, int, int]) -> str:
    for roi in p_obj.roi_boxes:
        if CoordinateSpace.bbox_iou(roi.bbox, bbox) > 0.15:
            return roi.role
    return "region"
