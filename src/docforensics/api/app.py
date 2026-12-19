"""FastAPI Service implementing Section 2 HTTP/Trust Contract + SHA-256 Cache, Webhooks & Expert Feedback."""

from __future__ import annotations

import hashlib
import io
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, Response, UploadFile, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from ..config import Settings, get_settings
from ..core.enums import JobStatus
from ..core.metrics import CONTENT_TYPE_LATEST, PROMETHEUS_AVAILABLE, QUEUE_DEPTH, generate_latest
from ..core.persian_catalog import describe_rule_fa, enrich_report_persian
from ..core.registry import RuleRegistry
from ..core.schemas import ForensicReport, JobCreateResponse, JobStatusResponse
from ..core.security import extract_safe_extension
from ..pipeline.orchestrator import ForensicOrchestrator
from ..plugins.l0_ingestion import detect_magic_signature
from ..storage.cache import ForensicCache
from ..storage.postgres import build_database
from ..storage.s3 import build_object_store
from ..worker.tasks import execute_forensic_job
from .ui import DASHBOARD_HTML


class FeedbackRequest(BaseModel):
    verdict: str = Field(..., pattern="^(confirmed_tampering|false_positive|needs_review)$")
    reviewer_note: str = Field(default="", max_length=1000)


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    cfg = settings or get_settings()
    db = build_database(cfg)
    store = build_object_store(cfg)
    cache = ForensicCache(
        redis_url=cfg.redis_url if cfg.enable_sha256_cache else "",
        enable_redis=cfg.enable_sha256_cache,
    )
    registry = RuleRegistry(cfg.rules_catalog_path)
    orchestrator = ForensicOrchestrator(cfg, registry=registry)

    app = FastAPI(
        title="DocForensics — Medical Document Authenticity & Tampering Analysis API",
        version=cfg.pipeline_version,
        description="Staged L0-L7 forensic pipeline with 397 rules, two independent axes (origin & content), SHA-256 cache, and strict trust boundaries.",
    )
    app.state.settings = cfg
    app.state.db = db
    app.state.store = store
    app.state.cache = cache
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
            "early_exit_enabled": cfg.enable_early_exit,
            "cache": cache.stats(),
        }

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        if PROMETHEUS_AVAILABLE and QUEUE_DEPTH is not None:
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
            "rules": [{**r.model_dump(), **describe_rule_fa(r.id, getattr(r, 'name', ''))} for r in rules],
            "v8_subrules_total": registry.v8_subrules_count,
            "grand_total_with_v8": len(rules) + registry.v8_subrules_count,
            "v8_domains": registry.v8_domains(),
            "v8_subrules": registry.v8_subrules(),
        }

    @app.post(
        "/v1/jobs",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=JobCreateResponse,
    )
    async def create_job(
        file: UploadFile = File(...),
        webhook_url: Optional[str] = Form(default=None),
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
            return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=resp.model_dump())

        # 4. Pre-check unsupported format (Section 2 -> 415)
        sig_mime = detect_magic_signature(data)
        declared_mime = (file.content_type or "").lower()
        if sig_mime is not None and sig_mime not in cfg.supported_mimes:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"unsupported_media_type:{sig_mime}",
            )
        if (
            sig_mime is None
            and declared_mime
            and declared_mime not in cfg.supported_mimes
            and declared_mime != "application/octet-stream"
        ):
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

        # 6. Check SHA-256 content cache before running full L0-L7
        cache_key = cache.make_key(
            sha256,
            pipeline_version=cfg.pipeline_version,
            policy_version=cfg.policy_version,
            profile_id=cfg.profile_id,
            early_exit=cfg.enable_early_exit,
        )
        cached_report = (
            cache.get_report(cache_key, target_job_id=job_id)
            if cfg.enable_sha256_cache
            else None
        )

        if cached_report is not None:
            db.save_report(cached_report, input_hash=sha256)
            final_status = cached_report.status
            report_for_webhook = cached_report
        elif cfg.inline_execution:
            report = execute_forensic_job(
                job_id,
                settings=cfg,
                db=db,
                store=store,
                orchestrator=orchestrator,
            )
            if cfg.enable_sha256_cache and report.status == JobStatus.COMPLETE:
                cache.set_report(cache_key, report)
            final_status = report.status
            report_for_webhook = report
        else:  # pragma: no cover
            from ..worker.tasks import run_job_task

            run_job_task.delay(job_id)
            final_status = JobStatus(job_row["status"])
            report_for_webhook = None

        # Enqueue optional HMAC-signed webhook callback via transactional outbox
        if webhook_url and webhook_url.startswith(("http://", "https://")) and hasattr(db, "enqueue_outbox_event"):
            db.enqueue_outbox_event(
                job_id,
                "job.completed.webhook",
                {
                    "webhook_url": webhook_url,
                    "body": {
                        "job_id": job_id,
                        "status": final_status.value,
                        "origin": report_for_webhook.origin.value if report_for_webhook else None,
                        "content": report_for_webhook.content.value if report_for_webhook else None,
                        "sha256": sha256,
                    },
                },
            )

        resp = JobCreateResponse(
            job_id=job_id,
            status=final_status,
            idempotency_key=idem_key,
            replayed=False,
        )
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=resp.model_dump())

    @app.get("/v1/jobs")
    def list_jobs(limit: int = 30) -> Dict[str, Any]:
        """List recent jobs with origin/content verdicts for the Expert Workbench history panel."""
        rows = db.list_recent_jobs(limit=max(1, min(limit, 200)))
        out = []
        for r in rows:
            rep = db.get_report(r["job_id"])
            out.append(
                {
                    "job_id": r["job_id"],
                    "status": r["status"],
                    "pages": int(r["pages_count"]),
                    "mime_type": r["mime_type"],
                    "received_at": r["received_at"],
                    "origin": rep.origin.value if rep else None,
                    "capture_path": rep.capture_path.value if rep else None,
                    "content": rep.content.value if rep else None,
                    "suspicion_percent": rep.suspicion_percent if rep else 0.0,
                }
            )
        return {"total": len(out), "jobs": out}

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
        if report.persian_summary is None:
            enriched = enrich_report_persian(report.model_dump(mode="json"))
            report = report.model_copy(update={"persian_summary": enriched["persian_summary"]})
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

    @app.get("/v1/jobs/{job_id}/preview")
    def get_job_preview(job_id: str, page: int = 1) -> Response:
        """Safe PNG preview of any page (PDF/TIFF/image) for the interactive expert overlay viewer."""
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job_not_found")
        raw = store.read_original(job["object_key"])
        mime = job.get("mime_type") or detect_magic_signature(raw) or ""
        page_idx = max(0, int(page) - 1)
        try:
            if mime == "application/pdf":
                import pypdfium2 as pdfium  # type: ignore

                doc = pdfium.PdfDocument(raw)
                idx = min(page_idx, max(0, len(doc) - 1))
                pil_img = doc[idx].render(scale=150 / 72.0).to_pil()
                doc.close()
            else:
                from PIL import Image

                im = Image.open(io.BytesIO(raw))
                n_frames = getattr(im, "n_frames", 1)
                if n_frames > 1:
                    im.seek(min(page_idx, n_frames - 1))
                pil_img = im.convert("RGB")
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            return Response(content=buf.getvalue(), media_type="image/png")
        except Exception:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="preview_unavailable")

    @app.post("/v1/jobs/{job_id}/feedback", status_code=status.HTTP_201_CREATED)
    def submit_expert_feedback(job_id: str, body: FeedbackRequest) -> Dict[str, Any]:
        """Record human expert review verdict for pilot calibration dataset (QLT-14)."""
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job_not_found")
        return db.save_feedback(job_id, body.verdict, body.reviewer_note)

    @app.get("/v1/jobs/{job_id}/feedback")
    def get_expert_feedback(job_id: str) -> Dict[str, Any]:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job_not_found")
        return {"job_id": job_id, "feedback": db.list_feedback(job_id=job_id)}

    return app


app = create_app()
