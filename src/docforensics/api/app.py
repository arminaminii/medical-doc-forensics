"""FastAPI Service implementing the exact Section 2 HTTP & Trust Boundary Contract."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import FastAPI, File, Header, HTTPException, Response, UploadFile, status
from fastapi.responses import HTMLResponse, JSONResponse

from ..config import Settings, get_settings
from ..core.enums import JobStatus
from ..core.metrics import CONTENT_TYPE_LATEST, QUEUE_DEPTH, PROMETHEUS_AVAILABLE, generate_latest
from ..core.registry import RuleRegistry
from ..core.schemas import ForensicReport, JobCreateResponse, JobStatusResponse
from ..core.security import extract_safe_extension
from ..pipeline.orchestrator import ForensicOrchestrator
from ..plugins.l0_ingestion import detect_magic_signature
from ..storage.database import ForensicDatabase
from ..storage.postgres import build_database
from ..storage.local import LocalObjectStore
from ..storage.s3 import build_object_store
from ..worker.tasks import execute_forensic_job
from .ui import DASHBOARD_HTML


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    cfg = settings or get_settings()
    db = ForensicDatabase(cfg.db_path)
    store = LocalObjectStore(cfg.storage_dir)
    registry = RuleRegistry(cfg.rules_catalog_path)
    orchestrator = ForensicOrchestrator(cfg, registry=registry)

    app = FastAPI(
        title="DocForensics — Medical Document Authenticity & Tampering Analysis API",
        version=cfg.pipeline_version,
        description="Staged L0-L7 forensic pipeline with 397 rules, two independent axes (origin & content), and strict trust boundaries.",
    )
    app.state.settings = cfg
    app.state.db = db
    app.state.store = store
    app.state.registry = registry
    app.state.orchestrator = orchestrator

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def expert_dashboard() -> HTMLResponse:
        return HTMLResponse(content=DASHBOARD_HTML)

    @app.get("/health")
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "pipeline_version": cfg.pipeline_version,
            "policy_version": cfg.policy_version,
            "rules_loaded": registry.total_count,
            "l6_disabled_rules": len(registry.disabled_l6_rules()),
        }

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        if PROMETHEUS_AVAILABLE:
            QUEUE_DEPTH.set(db.count_active_jobs())
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/v1/rules")
    def list_rules(stage: Optional[int] = None, family: Optional[str] = None) -> Dict[str, Any]:
        rules = registry.all_rules()
        if stage is not None:
            rules = [r for r in rules if r.stage == stage]
        if family is not None:
            fam = family.upper()
            rules = [r for r in rules if r.family == fam]
        return {
            "version": registry.version,
            "total": len(rules),
            "rules": [r.model_dump() for r in rules],
        }

    @app.post(
        "/v1/jobs",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=JobCreateResponse,
    )
    async def create_job(
        file: UploadFile = File(...),
        idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    ) -> JSONResponse:
        # 1. Queue backpressure BEFORE accepting payload (Section 2 -> 429 + Retry-After)
        active = db.count_active_jobs()
        if active >= cfg.max_queue_depth:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": str(cfg.retry_after_seconds)},
                content={"detail": "queue_backpressure_retry_later"},
            )

        # 2. Stream-read with hard byte cap BEFORE decode (Section 2 -> 413)
        chunks = []
        total = 0
        limit = cfg.max_file_bytes
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"file_exceeds_max_bytes:{limit}",
                )
            chunks.append(chunk)
        data = b"".join(chunks)
        if not data:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="empty_file")

        sha256 = hashlib.sha256(data).hexdigest()
        idem_key = (idempotency_key or f"auto-{uuid.uuid4().hex}").strip()

        # 3. Idempotency-Key check: same key + different SHA-256 -> 409 Conflict (Section 2)
        existing = db.get_job_by_idempotency_key(idem_key)
        if existing is not None:
            if existing["sha256"] != sha256:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="idempotency_key_reused_with_different_content",
                )
            resp = JobCreateResponse(
                job_id=existing["job_id"],
                status=JobStatus(existing["status"]),
                idempotency_key=idem_key,
                replayed=True,
            )
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content=resp.model_dump(),
            )

        # 4. Pre-check unsupported format (Section 2 -> 415)
        sig_mime = detect_magic_signature(data)
        declared_mime = (file.content_type or "").lower()
        if sig_mime is not None and sig_mime not in cfg.supported_mimes:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"unsupported_media_type:{sig_mime}",
            )
        if sig_mime is None and declared_mime and declared_mime not in cfg.supported_mimes and declared_mime != "application/octet-stream":
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"unsupported_media_type:{declared_mime}",
            )

        # 5. Persist immutable original + transactional outbox
        job_id = f"job-{uuid.uuid4().hex[:12]}"
        safe_ext = extract_safe_extension(file.filename)
        obj_key, _ = store.save_original(job_id, data, safe_ext)
        job_row, _ = db.create_job_with_outbox(
            job_id=job_id,
            idempotency_key=idem_key,
            sha256=sha256,
            byte_length=len(data),
            safe_ext=safe_ext,
            object_key=obj_key,
        )

        # 6. Execute inline (dev/test/single-node) or dispatch job_id to Celery queue
        if cfg.inline_execution:
            report = execute_forensic_job(
                job_id,
                settings=cfg,
                db=db,
                store=store,
                orchestrator=orchestrator,
            )
            final_status = report.status
        else:  # pragma: no cover
            from ..worker.tasks import run_job_task

            run_job_task.delay(job_id)
            final_status = JobStatus(job_row["status"])

        resp = JobCreateResponse(
            job_id=job_id,
            status=final_status,
            idempotency_key=idem_key,
            replayed=False,
        )
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=resp.model_dump())

    @app.get("/v1/jobs/{job_id}", response_model=JobStatusResponse)
    def get_job_status(job_id: str) -> JobStatusResponse:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job_not_found")
        return JobStatusResponse(
            job_id=job["job_id"],
            status=JobStatus(job["status"]),
            pages=int(job["pages_count"]),
            sha256=job["sha256"],
            mime_type=job["mime_type"],
            received_at=datetime.fromisoformat(job["received_at"]),
            updated_at=datetime.fromisoformat(job["updated_at"]),
            error_reason=job["error_reason"],
        )

    @app.get("/v1/jobs/{job_id}/report", response_model=ForensicReport)
    def get_job_report(job_id: str) -> ForensicReport:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job_not_found")
        report = db.get_report(job_id)
        if report is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"report_not_ready:status={job['status']}",
            )
        return report

    @app.get("/v1/jobs/{job_id}/artifacts/{artifact_name}")
    def get_job_artifact(job_id: str, artifact_name: str) -> Response:
        """Job-scoped derivative image access (Section 2)."""
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job_not_found")
        try:
            payload = store.read_derivative(job_id, artifact_name)
        except (FileNotFoundError, ValueError):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="artifact_not_found")
        media = "image/png" if artifact_name.endswith(".png") else "application/octet-stream"
        return Response(content=payload, media_type=media)

    return app


app = create_app()
