"""Domain enumerations aligned with Guide.html Sections 1-8."""

from __future__ import annotations

from enum import Enum


class JobStatus(str, Enum):
    RECEIVED = "received"
    VALIDATED = "validated"
    PLANNED = "planned"
    RUNNING = "running"
    COMPLETE = "complete"
    PARTIAL = "partial"
    INCONCLUSIVE = "inconclusive"
    QUARANTINED = "quarantined"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"


class OriginVerdict(str, Enum):
    """Axis 1: Creation & processing lineage (Section 1)."""

    VERIFIED_CAPTURE = "verified_capture"
    CONSISTENT_WITH_CAPTURE = "consistent_with_capture"
    PROCESSED = "processed"
    UNKNOWN = "unknown"


class AssessabilityVerdict(str, Enum):
    """Axis 3 (v5): Independent document visual assessability / sufficiency."""

    SUFFICIENT = "sufficient"
    PARTIAL = "partial"
    INSUFFICIENT = "insufficient"


class ContentVerdict(str, Enum):
    """Axis 2: Content tampering / localized modification (Section 1)."""

    LOCALIZED_CHANGE = "localized_change"
    SUSPICIOUS = "suspicious"
    NO_EVIDENCE = "no_evidence"
    INCONCLUSIVE = "inconclusive"


class CapturePath(str, Enum):
    CAMERA_PHOTO = "camera_photo"
    SCAN = "scan"
    SCREENSHOT = "screenshot"
    SCREEN_RECAPTURE = "screen_recapture"
    PRINT_RECAPTURE = "print_recapture"
    DIGITAL_NATIVE = "digital_native"
    UNKNOWN = "unknown"


class RuleStatus(str, Enum):
    """Per-rule execution outcome (Section 4)."""

    OBSERVED = "observed"
    CLEAR = "clear"
    INSUFFICIENT = "insufficient"
    NOT_APPLICABLE = "not_applicable"
    SKIPPED = "skipped"
    ERROR = "error"


class Stage(int, Enum):
    L0_INGESTION = 0
    L1_METADATA_STRUCT = 1
    L2_BASE_SIGNALS = 2
    L3_TEXT_TYPOGRAPHY = 3
    L4_DEEP_FORENSICS = 4
    L5_SPECIALIZED_AI = 5
    L6_DISABLED = 6
    L7_POLICY = 7


class PageType(str, Enum):
    VECTOR = "vector"
    RASTER = "raster"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class DocumentLabel(str, Enum):
    """Multi-label document modality classification (Section 3)."""

    DIGITAL = "digital"
    PRINTED = "printed"
    THERMAL = "thermal"
    HANDWRITTEN = "handwritten"
    SCAN = "scan"
    CAMERA = "camera"
    UNKNOWN = "unknown"


class HistoryTrust(str, Enum):
    """Trust level of a history event (Section 5)."""

    RECORDED = "recorded"
    VERIFIED = "verified"
    INFERRED = "inferred"
    UNKNOWN = "unknown"
