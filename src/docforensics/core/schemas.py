"""Pydantic v2 data contracts for API, plugins, evidence ledger, and reports."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

from .enums import (
    AssessabilityVerdict,
    CapturePath,
    ContentVerdict,
    DocumentLabel,
    HistoryTrust,
    JobStatus,
    OriginVerdict,
    PageType,
    RuleStatus,
)


class RuleDefinition(BaseModel):
    """A single row from the 397-rule catalog (Rules.json)."""

    id: str
    stage: int
    family: str
    tool: str
    input: str
    when: str
    limit: str
    test: str
    predicate_version: str = "1.0"
    enabled: bool = True


class PluginSpec(BaseModel):
    """Declarative plugin metadata (Section 4)."""

    id: str
    version: str
    stage: int
    rules_covered: List[str]
    requires: List[str] = Field(default_factory=list)
    provides: List[str] = Field(default_factory=list)
    applicable_if: str = "always"
    trigger: str = "stage_default"
    device: str = "cpu"
    cost_class: str = "low"  # low | medium | high | gpu
    timeout: float = 30.0
    memory_limit_mb: int = 512
    calibration_id: Optional[str] = None
    fallback: Optional[str] = None


class RuleResult(BaseModel):
    """Standardized result vector for every control/rule (Section 4)."""

    rule_id: str
    stage: int
    family: str
    page: Optional[int] = None
    status: RuleStatus
    reason: str = ""
    raw_value: Any = None
    unit: Optional[str] = None
    reference_group: Optional[str] = None
    sample_count: Optional[int] = None
    quality: Optional[float] = None
    bbox: Optional[Tuple[int, int, int, int]] = None  # [x0, y0, x1, y1) in original_px
    space: str = "original_px"
    evidence_ref: Optional[str] = None
    alternative: Optional[str] = None
    duration_ms: float = 0.0
    plugin_id: str = ""
    plugin_version: str = "1.0"


class HistoryEvent(BaseModel):
    """Structured provenance/history event (Section 5)."""

    action: str
    software: Optional[str] = None
    raw_timestamp: Optional[str] = None
    timezone: Optional[str] = None  # Never assume UTC when missing
    source: str
    revision: Optional[int] = None
    trust: HistoryTrust = HistoryTrust.RECORDED


class Finding(BaseModel):
    """Reportable forensic finding tied to exact coordinates and rules (Section 8)."""

    page: int
    space: str = "original_px"
    size: List[int]  # [width, height]
    bbox: List[int]  # [x0, y0, x1, y1)
    field: str = "region"
    rules: List[str]
    severity: str = "moderate"  # low | moderate | high
    summary: str = ""
    alternative: str = "unexplained_variation"
    evidence_refs: List[str] = Field(default_factory=list)


class CoverageReport(BaseModel):
    pages: int = 0
    failed: List[int] = Field(default_factory=list)
    skipped: List[str] = Field(default_factory=list)
    executed_rules: int = 0
    observed_rules: int = 0
    clear_rules: int = 0
    insufficient_rules: int = 0
    not_applicable_rules: int = 0
    error_rules: int = 0
    disabled_l6_rules: int = 7


class PageSummary(BaseModel):
    page: int
    page_type: PageType = PageType.UNKNOWN
    width: int = 0
    height: int = 0
    labels: List[DocumentLabel] = Field(default_factory=list)
    quality_score: Optional[float] = None
    failed: bool = False
    error: Optional[str] = None
    artifacts: Dict[str, str] = Field(default_factory=dict)
    assessability_verdict: str = "sufficient"
    assessability_reasons: List[str] = Field(default_factory=list)


class VersionsInfo(BaseModel):
    pipeline: str = "1.0"
    policy: str = "pilot"
    profile_id: str = "medical-doc-pilot-v1"
    rules_catalog_version: str = "1.0"
    config_hash: str = ""
    tools: Dict[str, str] = Field(default_factory=dict)


class OriginDetails(BaseModel):
    verdict: OriginVerdict = OriginVerdict.UNKNOWN
    capture_path: CapturePath = CapturePath.UNKNOWN
    claimed_software: Optional[str] = None
    claimed_device: Optional[str] = None
    recompressed: Optional[bool] = None
    rescaled: Optional[bool] = None
    history: List[HistoryEvent] = Field(default_factory=list)


class AssessabilityReport(BaseModel):
    """Independent 3rd axis (v5): Is the uploaded file visually sufficient for full forensic review?"""

    verdict: AssessabilityVerdict = AssessabilityVerdict.SUFFICIENT
    score: float = 1.0
    reasons: List[str] = Field(default_factory=list)
    recommended_action: str = "accept_for_review"


class ForensicReport(BaseModel):
    """Final forensic report matching Section 8 JSON contract."""

    job_id: str
    status: JobStatus
    origin: OriginVerdict
    capture_path: CapturePath
    content: ContentVerdict
    assessability: AssessabilityReport = Field(default_factory=AssessabilityReport)
    shadow_results: List[Dict[str, Any]] = Field(default_factory=list)
    probability: Optional[float] = None  # Must remain null unless calibrated
    suspicion_percent: float = 0.0  # 0..100 display percentage (calibrated when available, else evidence index)
    suspicion_basis: str = "evidence_index_uncalibrated"
    sha256: str = ""
    mime_type: str = ""
    byte_length: int = 0
    received_at: Optional[datetime] = None
    findings: List[Finding] = Field(default_factory=list)
    origin_details: OriginDetails = Field(default_factory=OriginDetails)
    pages: List[PageSummary] = Field(default_factory=list)
    coverage: CoverageReport = Field(default_factory=CoverageReport)
    policy_notes: List[str] = Field(default_factory=list)
    gate_decisions: List[Dict[str, Any]] = Field(default_factory=list)
    versions: VersionsInfo = Field(default_factory=VersionsInfo)
    rule_results: List[RuleResult] = Field(default_factory=list)
    persian_summary: Optional[Dict[str, Any]] = None


class JobCreateResponse(BaseModel):
    job_id: str
    status: JobStatus
    idempotency_key: str
    replayed: bool = False


class JobStatusResponse(BaseModel):
    job_id: str
    status: JobStatus
    pages: int = 0
    sha256: str = ""
    mime_type: str = ""
    received_at: datetime
    updated_at: datetime
    error_reason: Optional[str] = None
