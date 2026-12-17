"""Shared job and page execution context with buffer lifecycle management (Section 4 & 6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
import numpy as np

from ..config import Settings
from ..core.coordinates import CoordinateSpace
from ..core.enums import DocumentLabel, JobStatus, PageType
from ..core.schemas import HistoryEvent, RuleResult


@dataclass
class TextBox:
    """Normalized text box in original_px coordinates (Section 6)."""

    text_raw: str
    text_norm: str
    bbox: Tuple[int, int, int, int]  # [x0, y0, x1, y1)
    confidence: float = 1.0
    role: str = "body"  # body | title | amount | date | name | count | id | header
    style: str = "printed"  # printed | handwritten | unknown
    source: str = "ocr"  # ocr | pdf_text
    reverse_map: Dict[int, int] = field(default_factory=dict)
    hidden_chars: List[str] = field(default_factory=list)


@dataclass
class PageContext:
    """Holds per-page rasters, shared OpenCV/NumPy maps, PDF layer data, and buffers."""

    page_number: int  # 1-based
    page_type: PageType = PageType.UNKNOWN
    coords: Optional[CoordinateSpace] = None
    # Native raster (RGB uint8, unchanged pixel values for noise/freq analysis)
    native_rgb: Optional[np.ndarray] = None
    alpha_channel: Optional[np.ndarray] = None
    # Shared L2 computed maps (Section 6)
    gray: Optional[np.ndarray] = None
    grad_x: Optional[np.ndarray] = None
    grad_y: Optional[np.ndarray] = None
    grad_mag: Optional[np.ndarray] = None
    integral_sum: Optional[np.ndarray] = None
    integral_sq: Optional[np.ndarray] = None
    flat_mask: Optional[np.ndarray] = None
    text_mask: Optional[np.ndarray] = None
    edge_mask: Optional[np.ndarray] = None
    # Embedded native JPEG stream (if single-image or DCTDecode PDF XObject)
    native_jpeg_bytes: Optional[bytes] = None
    # Classification & quality
    labels: List[DocumentLabel] = field(default_factory=list)
    quality_score: Optional[float] = None
    is_color: bool = True
    # Extracted text / PDF metadata
    pdf_text_boxes: List[TextBox] = field(default_factory=list)
    ocr_text_boxes: List[TextBox] = field(default_factory=list)
    roi_boxes: List[TextBox] = field(default_factory=list)
    pdf_info: Dict[str, Any] = field(default_factory=dict)
    # Arbitrary shared feature dictionary (freed after last consumer)
    features: Dict[str, Any] = field(default_factory=dict)
    # Artifacts generated for this page (heatmaps, overlays)
    artifacts: Dict[str, str] = field(default_factory=dict)
    # Fault isolation (Section 2: failure on one page never drops others)
    failed: bool = False
    error: Optional[str] = None

    def release_heavy_buffers(self) -> None:
        """Free large float32/image buffers once page processing finishes (Section 10)."""
        self.grad_x = None
        self.grad_y = None
        self.grad_mag = None
        self.integral_sum = None
        self.integral_sq = None
        self.native_rgb = None
        self.gray = None


@dataclass
class JobContext:
    """Mutable execution state for a single forensic job (1 file = 1 job)."""

    job_id: str
    raw_bytes: bytes
    original_path: Path
    safe_ext: str
    settings: Settings
    received_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    sha256: str = ""
    byte_length: int = 0
    mime_type: str = ""
    detected_format: str = ""
    status: JobStatus = JobStatus.RECEIVED
    error_reason: Optional[str] = None

    # Job-level extracted metadata & provenance
    metadata: Dict[str, Any] = field(default_factory=dict)
    provenance: Dict[str, Any] = field(default_factory=dict)
    pdf_doc_info: Dict[str, Any] = field(default_factory=dict)
    history_events: List[HistoryEvent] = field(default_factory=list)

    # Pages (1-based indexed)
    pages: List[PageContext] = field(default_factory=list)

    # Triggers for conditional L3/L4/L5 stages
    triggers: Set[str] = field(default_factory=set)
    is_audit_sample: bool = False
    early_exit_used: bool = False

    # Ledger of all rule executions & gate decisions
    rule_results: List[RuleResult] = field(default_factory=list)
    gate_decisions: List[Dict[str, Any]] = field(default_factory=list)
    tools_versions: Dict[str, str] = field(default_factory=dict)
    shared_features: Dict[str, Any] = field(default_factory=dict)

    # Callback to save derivative files via ObjectStore
    save_derivative_fn: Optional[Callable[[str, bytes], str]] = None

    def add_result(self, result: RuleResult) -> None:
        self.rule_results.append(result)

    def add_gate_decision(
        self, stage: int, decision: str, executed: List[str], skipped: List[str], reason: str
    ) -> None:
        self.gate_decisions.append(
            {
                "stage": f"L{stage}",
                "decision": decision,
                "executed": executed,
                "skipped": skipped,
                "reason": reason,
            }
        )

    def save_derivative(self, name: str, data: bytes) -> Optional[str]:
        if self.save_derivative_fn is None:
            return None
        return self.save_derivative_fn(name, data)
