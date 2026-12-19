"""Django 5 Views & JSON API wrapping the DocForensics v8.3 engine."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from functools import lru_cache
from typing import Any, Dict

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from docforensics.api.ui import render_dashboard_html
from docforensics.config import Settings, get_settings
from docforensics.core.persian_catalog import describe_rule_fa, enrich_report_persian
from docforensics.core.registry import RuleRegistry
from docforensics.core.security import extract_safe_extension
from datetime import datetime, timezone
from docforensics.pipeline.context import JobContext
from docforensics.pipeline.orchestrator import ForensicOrchestrator
from docforensics.plugins.l0_ingestion import detect_magic_signature
from docforensics.storage.s3 import build_object_store

from .models import ExpertReview, ForensicCase


@lru_cache(maxsize=1)
def _engine() -> Dict[str, Any]:
    cfg: Settings = get_settings()
    registry = RuleRegistry(cfg.rules_catalog_path)
    orchestrator = ForensicOrchestrator(cfg, registry=registry)
    store = build_object_store(cfg)
    return {"cfg": cfg, "registry": registry, "orchestrator": orchestrator, "store": store}


@require_GET
def dashboard(request: HttpRequest) -> HttpResponse:
    """Serve the modern executive Persian RTL dashboard powered by Django 5."""
    html = render_dashboard_html("Django 5 + DocForensics v8.3")
    return HttpResponse(html, content_type="text/html; charset=utf-8")


@require_GET
def health(request: HttpRequest) -> JsonResponse:
    eng = _engine()
    cfg = eng["cfg"]
    reg = eng["registry"]
    return JsonResponse(
        {
            "status": "ok",
            "backend": "django",
            "pipeline_version": cfg.pipeline_version,
            "policy_version": cfg.policy_version,
            "rules_loaded": reg.total_count,
            "l6_disabled_rules": len(reg.disabled_l6_rules()),
            "cases_stored": ForensicCase.objects.count(),
        }
    )


@require_GET
def list_rules(request: HttpRequest) -> JsonResponse:
    reg = _engine()["registry"]
    rules = reg.all_rules()
    stage = request.GET.get("stage")
    family = request.GET.get("family")
    if stage is not None and stage.isdigit():
        rules = [r for r in rules if r.stage == int(stage)]
    if family:
        fam = family.upper()
        rules = [r for r in rules if r.family == fam]
    return JsonResponse(
        {
            "version": reg.version,
            "total": len(rules),
            "rules": [{**r.model_dump(), **describe_rule_fa(r.id, getattr(r, 'name', ''))} for r in rules],
            "v8_subrules_total": reg.v8_subrules_count,
            "grand_total_with_v8": len(rules) + reg.v8_subrules_count,
            "v8_domains": reg.v8_domains(),
            "v8_subrules": reg.v8_subrules(),
        }
    )


@csrf_exempt
@require_http_methods(["GET", "POST"])
def jobs_collection(request: HttpRequest) -> JsonResponse:
    if request.method == "GET":
        limit = max(1, min(int(request.GET.get("limit", "30")), 200))
        qs = ForensicCase.objects.all()[:limit]
        out = [
            {
                "job_id": c.job_id,
                "filename": c.original_filename,
                "status": c.status,
                "pages": c.pages_count,
                "mime_type": c.mime_type,
                "received_at": c.created_at.isoformat(),
                "origin": c.origin_verdict,
                "capture_path": c.capture_path,
                "content": c.content_verdict,
                "assessability": c.assessability_verdict,
                "suspicion_percent": c.suspicion_percent,
                "findings_count": c.findings_count,
            }
            for c in qs
        ]
        return JsonResponse({"total": len(out), "jobs": out})

    # POST: analyze uploaded file (1 file = 1 job)
    uploaded = request.FILES.get("file")
    if uploaded is None:
        return JsonResponse({"detail": "missing_file"}, status=400)

    eng = _engine()
    cfg: Settings = eng["cfg"]
    store = eng["store"]
    orchestrator: ForensicOrchestrator = eng["orchestrator"]

    data = uploaded.read()
    if not data:
        return JsonResponse({"detail": "empty_file"}, status=400)
    if len(data) > cfg.max_file_bytes:
        return JsonResponse({"detail": f"file_exceeds_max_bytes:{cfg.max_file_bytes}"}, status=413)

    sig_mime = detect_magic_signature(data)
    if sig_mime is not None and sig_mime not in cfg.supported_mimes:
        return JsonResponse({"detail": f"unsupported_media_type:{sig_mime}"}, status=415)

    job_id = f"dj-{uuid.uuid4().hex[:12]}"
    sha256 = hashlib.sha256(data).hexdigest()
    safe_ext = extract_safe_extension(uploaded.name)
    obj_key, _ = store.save_original(job_id, data, safe_ext)

    orig_path = store.get_original_path(obj_key)
    ctx = JobContext(
        job_id=job_id,
        raw_bytes=data,
        original_path=orig_path,
        safe_ext=safe_ext,
        settings=cfg,
        received_at=datetime.now(timezone.utc),
        save_derivative_fn=lambda name, payload: store.save_derivative(job_id, name, payload),
    )
    report = orchestrator.run_job(ctx)
    report_dict = enrich_report_persian(report.model_dump(mode="json"))

    ForensicCase.objects.create(
        job_id=job_id,
        original_filename=(uploaded.name or "")[:255],
        sha256=sha256,
        mime_type=report.mime_type or (sig_mime or ""),
        byte_length=len(data),
        pages_count=max(1, len(report.pages)),
        object_key=obj_key,
        status=report.status.value,
        origin_verdict=report.origin.value,
        capture_path=report.capture_path.value,
        content_verdict=report.content.value,
        assessability_verdict=report.assessability.verdict.value,
        suspicion_percent=float(report.suspicion_percent or 0.0),
        findings_count=len(report.findings),
        report_json=report_dict,
    )

    return JsonResponse(
        {
            "job_id": job_id,
            "status": report.status.value,
            "replayed": False,
        },
        status=202,
    )


@require_GET
def job_report(request: HttpRequest, job_id: str) -> JsonResponse:
    case = ForensicCase.objects.filter(job_id=job_id).first()
    if case is None:
        return JsonResponse({"detail": "job_not_found"}, status=404)
    data = dict(case.report_json or {})
    if "persian_summary" not in data:
        data = enrich_report_persian(data)
    return JsonResponse(data)


@require_GET
def job_preview(request: HttpRequest, job_id: str) -> HttpResponse:
    case = ForensicCase.objects.filter(job_id=job_id).first()
    if case is None:
        return JsonResponse({"detail": "job_not_found"}, status=404)
    store = _engine()["store"]
    raw = store.read_original(case.object_key)
    mime = case.mime_type or detect_magic_signature(raw) or ""
    page_idx = max(0, int(request.GET.get("page", "1")) - 1)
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
        return HttpResponse(buf.getvalue(), content_type="image/png")
    except Exception:
        return JsonResponse({"detail": "preview_unavailable"}, status=404)


@require_GET
def job_artifact(request: HttpRequest, job_id: str, artifact_name: str) -> HttpResponse:
    if not ForensicCase.objects.filter(job_id=job_id).exists():
        return JsonResponse({"detail": "job_not_found"}, status=404)
    store = _engine()["store"]
    try:
        payload = store.read_derivative(job_id, artifact_name)
    except (FileNotFoundError, ValueError):
        return JsonResponse({"detail": "artifact_not_found"}, status=404)
    media = "image/png" if artifact_name.endswith(".png") else "application/octet-stream"
    return HttpResponse(payload, content_type=media)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def job_feedback(request: HttpRequest, job_id: str) -> JsonResponse:
    case = ForensicCase.objects.filter(job_id=job_id).first()
    if case is None:
        return JsonResponse({"detail": "job_not_found"}, status=404)
    if request.method == "GET":
        items = [
            {
                "id": r.id,
                "verdict": r.verdict,
                "reviewer_note": r.reviewer_note,
                "created_at": r.created_at.isoformat(),
            }
            for r in case.reviews.all()
        ]
        return JsonResponse({"job_id": job_id, "feedback": items})

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"detail": "invalid_json"}, status=400)
    verdict = str(payload.get("verdict", "")).strip()
    if verdict not in {"confirmed_tampering", "false_positive", "needs_review"}:
        return JsonResponse({"detail": "invalid_verdict"}, status=400)
    note = str(payload.get("reviewer_note", ""))[:1000]
    rev = ExpertReview.objects.create(case=case, verdict=verdict, reviewer_note=note)
    return JsonResponse(
        {
            "id": rev.id,
            "job_id": job_id,
            "verdict": rev.verdict,
            "reviewer_note": rev.reviewer_note,
            "created_at": rev.created_at.isoformat(),
        },
        status=201,
    )
