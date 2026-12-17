"""Prometheus observability metrics without PII labels (Section 10)."""

from __future__ import annotations

try:
    from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST

    JOBS_TOTAL = Counter(
        "docforensics_jobs_total",
        "Total jobs by final status",
        ["status", "mime_family"],
    )
    PAGES_PROCESSED = Counter(
        "docforensics_pages_processed_total",
        "Total pages processed",
        ["page_type", "outcome"],
    )
    STAGE_DURATION = Histogram(
        "docforensics_stage_duration_seconds",
        "Execution duration per forensic funnel stage",
        ["stage"],
        buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 60.0),
    )
    DEEP_ROUTING_RATIO = Counter(
        "docforensics_deep_routing_total",
        "Pages routed to deep stages L4/L5",
        ["stage"],
    )
    QUEUE_DEPTH = Gauge(
        "docforensics_queue_depth",
        "Current pending jobs in queue",
    )
    PROMETHEUS_AVAILABLE = True
except Exception:  # pragma: no cover
    PROMETHEUS_AVAILABLE = False
    CONTENT_TYPE_LATEST = "text/plain; charset=utf-8"
    QUEUE_DEPTH = None

    def generate_latest() -> bytes:
        return b"# prometheus_client not installed\n"


def record_job_metric(status: str, mime_type: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    family = mime_type.split("/")[0] if "/" in mime_type else "unknown"
    JOBS_TOTAL.labels(status=status, mime_family=family).inc()


def record_stage_duration(stage: int, seconds: float) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    STAGE_DURATION.labels(stage=f"L{stage}").observe(seconds)


def record_page_metric(page_type: str, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    PAGES_PROCESSED.labels(page_type=page_type, outcome=outcome).inc()
