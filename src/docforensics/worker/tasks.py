"""Idempotent job execution task (carries only job_id on the queue per Section 2)."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from ..config import Settings, get_settings
from ..core.enums import JobStatus
from ..core.schemas import ForensicReport
from ..pipeline.context import JobContext
from ..pipeline.orchestrator import ForensicOrchestrator
from ..storage.database import ForensicDatabase
from ..storage.postgres import build_database
from ..storage.local import LocalObjectStore
from ..storage.s3 import build_object_store
from .celery_app import celery_app


def execute_forensic_job(
    job_id: str,
    *,
    settings: Optional[Settings] = None,
    db: Optional[ForensicDatabase] = None,
    store: Optional[LocalObjectStore] = None,
    orchestrator: Optional[ForensicOrchestrator] = None,
) -> ForensicReport:
    """Idempotently execute a job from durable storage and persist its final report."""
    cfg = settings or get_settings()
    database = db or ForensicDatabase(cfg.db_path)
    obj_store = store or LocalObjectStore(cfg.storage_dir)
    orch = orchestrator or ForensicOrchestrator(cfg)

    job = database.get_job(job_id)
    if not job:
        raise KeyError(f"Job not found: {job_id}")

    # Idempotency guard against duplicate queue delivery (T12)
    existing_report = database.get_report(job_id)
    if existing_report is not None and job["status"] in (
        JobStatus.COMPLETE.value,
        JobStatus.PARTIAL.value,
        JobStatus.INCONCLUSIVE.value,
        JobStatus.QUARANTINED.value,
        JobStatus.UNSUPPORTED.value,
    ):
        return existing_report

    raw_bytes = obj_store.read_original(job["object_key"])
    orig_path = obj_store.get_original_path(job["object_key"])

    def _save_deriv(name: str, payload: bytes) -> str:
        key = obj_store.save_derivative(job_id, name, payload)
        database.save_artifact(job_id, kind="derivative", name=name, object_key=key)
        return key

    ctx = JobContext(
        job_id=job_id,
        raw_bytes=raw_bytes,
        original_path=orig_path,
        safe_ext=job["safe_ext"],
        settings=cfg,
        received_at=datetime.fromisoformat(job["received_at"]),
        save_derivative_fn=_save_deriv,
    )

    report = orch.run_job(ctx)

    # Move unsafe files to quarantine zone (Section 2)
    new_obj_key = job["object_key"]
    if report.status == JobStatus.QUARANTINED:
        new_obj_key = obj_store.quarantine_original(job_id, job["object_key"])

    database.update_job_status(
        job_id,
        report.status,
        mime_type=report.mime_type,
        pages_count=report.coverage.pages,
        object_key=new_obj_key,
        error_reason=ctx.error_reason,
    )
    database.save_report(report, input_hash=report.sha256 or job["sha256"])
    return report


if celery_app is not None:

    @celery_app.task(
        name="docforensics.worker.tasks.run_job_task",
        bind=True,
        autoretry_for=(OSError, TimeoutError),
        retry_backoff=True,
        retry_backoff_max=120,
        max_retries=3,
    )
    def run_job_task(self, job_id: str) -> str:  # pragma: no cover
        report = execute_forensic_job(job_id)
        return report.status.value
