"""Application settings and runtime limits (Section 2 & 10 of Guide)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet


def _env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    return int(val) if val is not None else default


def _env_float(name: str, default: float) -> float:
    val = os.getenv(name)
    return float(val) if val is not None else default


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Centralized, environment-overridable configuration."""

    app_name: str = "DocForensics"
    pipeline_version: str = "1.0"
    policy_version: str = "pilot"
    profile_id: str = "medical-doc-pilot-v1"

    # Paths
    base_dir: Path = field(
        default_factory=lambda: Path(__file__).resolve().parents[2]
    )
    storage_dir: Path = field(
        default_factory=lambda: Path(os.getenv("DOCFORENSICS_STORAGE_DIR", "./data/storage"))
    )
    db_path: Path = field(
        default_factory=lambda: Path(os.getenv("DOCFORENSICS_DB_PATH", "./data/docforensics.db"))
    )
    database_url: str = field(
        default_factory=lambda: os.getenv("DATABASE_URL", "")
    )
    s3_bucket: str = field(
        default_factory=lambda: os.getenv("DOCFORENSICS_S3_BUCKET", "")
    )
    s3_endpoint_url: str = field(
        default_factory=lambda: os.getenv("DOCFORENSICS_S3_ENDPOINT", "")
    )
    s3_region: str = field(
        default_factory=lambda: os.getenv("DOCFORENSICS_S3_REGION", "us-east-1")
    )
    s3_prefix: str = field(
        default_factory=lambda: os.getenv("DOCFORENSICS_S3_PREFIX", "")
    )
    rules_catalog_path: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "DOCFORENSICS_RULES_CATALOG",
                str(Path(__file__).resolve().parents[2] / "config" / "rules_catalog.json"),
            )
        )
    )

    # Queue & Infrastructure (RabbitMQ / Celery / Redis)
    broker_url: str = field(
        default_factory=lambda: os.getenv("CELERY_BROKER_URL", "amqp://guest:guest@rabbitmq:5672//")
    )
    redis_url: str = field(
        default_factory=lambda: os.getenv("REDIS_URL", "redis://redis:6379/0")
    )
    inline_execution: bool = field(
        default_factory=lambda: _env_bool("DOCFORENSICS_INLINE_EXECUTION", True)
    )
    max_queue_depth: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_MAX_QUEUE_DEPTH", 500)
    )
    retry_after_seconds: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_RETRY_AFTER", 30)
    )

    # Hard security & resource ceilings (Section 2 - checked BEFORE decode)
    max_file_bytes: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_MAX_FILE_BYTES", 50 * 1024 * 1024)
    )
    max_decoded_pixels: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_MAX_PIXELS", 80_000_000)
    )
    max_pages: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_MAX_PAGES", 50)
    )
    max_pdf_depth: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_MAX_PDF_DEPTH", 64)
    )
    subprocess_timeout_sec: float = field(
        default_factory=lambda: _env_float("DOCFORENSICS_SUBPROCESS_TIMEOUT", 15.0)
    )
    subprocess_mem_mb: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_SUBPROCESS_MEM_MB", 512)
    )

    # Supported formats (Section 1)
    enable_heic: bool = field(
        default_factory=lambda: _env_bool("DOCFORENSICS_ENABLE_HEIC", False)
    )
    enable_webp: bool = field(
        default_factory=lambda: _env_bool("DOCFORENSICS_ENABLE_WEBP", False)
    )

    # Pipeline controls
    enable_early_exit: bool = field(
        default_factory=lambda: _env_bool("DOCFORENSICS_ENABLE_EARLY_EXIT", False)
    )
    audit_sample_rate: float = field(
        default_factory=lambda: _env_float("DOCFORENSICS_AUDIT_SAMPLE_RATE", 0.05)
    )
    enable_dev_profiles: bool = field(
        default_factory=lambda: _env_bool("DOCFORENSICS_ENABLE_DEV_PROFILES", False)
    )
    enable_ai_models: bool = field(
        default_factory=lambda: _env_bool("DOCFORENSICS_ENABLE_AI_MODELS", False)
    )
    ai_weights_dir: Path = field(
        default_factory=lambda: Path(os.getenv("DOCFORENSICS_AI_WEIGHTS_DIR", "./models"))
    )
    pdf_render_dpi: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_PDF_RENDER_DPI", 200)
    )
    retention_days: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_RETENTION_DAYS", 30)
    )
    allow_gps_extraction: bool = field(
        default_factory=lambda: _env_bool("DOCFORENSICS_ALLOW_GPS", False)
    )
    webhook_secret: str = field(
        default_factory=lambda: os.getenv("DOCFORENSICS_WEBHOOK_SECRET", "")
    )
    calibration_model_path: str = field(
        default_factory=lambda: os.getenv("DOCFORENSICS_CALIBRATION_MODEL", "")
    )
    enable_sha256_cache: bool = field(
        default_factory=lambda: _env_bool("DOCFORENSICS_ENABLE_SHA256_CACHE", True)
    )
    onnx_batch_size: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_ONNX_BATCH_SIZE", 8)
    )
    page_parallel_workers: int = field(
        default_factory=lambda: _env_int("DOCFORENSICS_PAGE_WORKERS", 4)
    )

    @property
    def supported_mimes(self) -> FrozenSet[str]:
        mimes = {
            "image/jpeg",
            "image/png",
            "image/tiff",
            "application/pdf",
        }
        if self.enable_heic:
            mimes.update({"image/heic", "image/heif"})
        if self.enable_webp:
            mimes.add("image/webp")
        return frozenset(mimes)


def get_settings() -> Settings:
    return Settings()
