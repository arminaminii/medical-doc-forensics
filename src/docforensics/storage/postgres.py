"""PostgreSQL persistence backend with full Section 10 schema parity and SQLite fallback."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from ..core.enums import JobStatus
from ..core.schemas import ForensicReport
from .database import ForensicDatabase


PG_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE NOT NULL,
    sha256 TEXT NOT NULL,
    byte_length BIGINT NOT NULL,
    mime_type TEXT NOT NULL DEFAULT '',
    safe_ext TEXT NOT NULL DEFAULT '',
    object_key TEXT NOT NULL,
    status TEXT NOT NULL,
    pages_count INTEGER NOT NULL DEFAULT 0,
    error_reason TEXT,
    received_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS outbox (
    id BIGSERIAL PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    dispatched BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
    id BIGSERIAL PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    page INTEGER,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    object_key TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS pages (
    id BIGSERIAL PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    page_type TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    labels_json JSONB NOT NULL,
    quality_score DOUBLE PRECISION,
    failed BOOLEAN NOT NULL DEFAULT FALSE,
    error TEXT,
    UNIQUE(job_id, page_number)
);

CREATE TABLE IF NOT EXISTS features (
    id BIGSERIAL PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    page_number INTEGER,
    feature_name TEXT NOT NULL,
    value_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS rule_runs (
    id BIGSERIAL PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    page_number INTEGER,
    input_hash TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    stage INTEGER NOT NULL,
    plugin_id TEXT NOT NULL,
    plugin_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    result_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    UNIQUE(job_id, page_number, input_hash, rule_id, plugin_version, config_hash)
);

CREATE TABLE IF NOT EXISTS findings (
    id BIGSERIAL PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    field TEXT NOT NULL,
    bbox_json JSONB NOT NULL,
    rules_json JSONB NOT NULL,
    severity TEXT NOT NULL,
    alternative TEXT NOT NULL,
    summary TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    job_id TEXT PRIMARY KEY REFERENCES jobs(job_id) ON DELETE CASCADE,
    origin TEXT NOT NULL,
    capture_path TEXT NOT NULL,
    content TEXT NOT NULL,
    report_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS versions (
    job_id TEXT PRIMARY KEY REFERENCES jobs(job_id) ON DELETE CASCADE,
    pipeline_version TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    tools_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
"""


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PostgresForensicDatabase:
    """Production PostgreSQL database backend using psycopg (v3) with identical API to ForensicDatabase."""

    def __init__(self, database_url: str, *, auto_init: bool = True) -> None:
        self.database_url = database_url
        try:
            import psycopg  # type: ignore
            from psycopg.rows import dict_row  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "psycopg[binary] is required for PostgreSQL backend. Install with `pip install psycopg[binary]`."
            ) from exc
        self._psycopg = psycopg
        self._dict_row = dict_row
        if auto_init:
            self._init_schema()

    def _connect(self):
        return self._psycopg.connect(self.database_url, row_factory=self._dict_row)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(PG_SCHEMA_SQL)
            conn.commit()

    def count_active_jobs(self) -> int:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM jobs WHERE status IN (%s, %s)",
                    (JobStatus.QUEUED.value, JobStatus.PROCESSING.value),
                )
                row = cur.fetchone()
                return int(row["cnt"]) if row else 0

    def get_job_by_idempotency_key(self, key: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM jobs WHERE idempotency_key = %s", (key,))
                row = cur.fetchone()
                return dict(row) if row else None

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM jobs WHERE job_id = %s", (job_id,))
                row = cur.fetchone()
                return dict(row) if row else None

    def create_job_with_outbox(
        self,
        *,
        job_id: str,
        idempotency_key: str,
        sha256: str,
        byte_length: int,
        safe_ext: str,
        object_key: str,
        mime_type: str = "",
    ) -> Tuple[str, Dict[str, Any]]:
        now = _utcnow_iso()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM jobs WHERE idempotency_key = %s", (idempotency_key,))
                existing = cur.fetchone()
                if existing:
                    if existing["sha256"] == sha256:
                        return "existing", dict(existing)
                    return "conflict", dict(existing)

                cur.execute(
                    """
                    INSERT INTO jobs (
                        job_id, idempotency_key, sha256, byte_length, mime_type,
                        safe_ext, object_key, status, received_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        job_id, idempotency_key, sha256, byte_length, mime_type,
                        safe_ext, object_key, JobStatus.QUEUED.value, now, now,
                    ),
                )
                cur.execute(
                    """
                    INSERT INTO outbox (job_id, event_type, payload_json, dispatched, created_at)
                    VALUES (%s, %s, %s::jsonb, FALSE, %s)
                    """,
                    (job_id, "job.queued", json.dumps({"job_id": job_id}), now),
                )
                cur.execute("SELECT * FROM jobs WHERE job_id = %s", (job_id,))
                created = cur.fetchone()
            conn.commit()
            return "created", dict(created)

    def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        *,
        mime_type: Optional[str] = None,
        pages_count: Optional[int] = None,
        error_reason: Optional[str] = None,
    ) -> None:
        now = _utcnow_iso()
        sets = ["status = %s", "updated_at = %s"]
        params: List[Any] = [status.value, now]
        if mime_type is not None:
            sets.append("mime_type = %s")
            params.append(mime_type)
        if pages_count is not None:
            sets.append("pages_count = %s")
            params.append(pages_count)
        if error_reason is not None:
            sets.append("error_reason = %s")
            params.append(error_reason)
        params.append(job_id)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE job_id = %s", params)
            conn.commit()

    def save_artifact(
        self,
        *,
        job_id: str,
        kind: str,
        name: str,
        object_key: str,
        page: Optional[int] = None,
    ) -> None:
        now = _utcnow_iso()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO artifacts (job_id, page, kind, name, object_key, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (job_id, page, kind, name, object_key, now),
                )
            conn.commit()

    def save_report(self, report: ForensicReport, input_hash: str) -> None:
        now = _utcnow_iso()
        cfg_hash = report.versions.config_hash if report.versions else "default"
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE jobs SET status = %s, mime_type = %s, pages_count = %s, updated_at = %s
                    WHERE job_id = %s
                    """,
                    (report.status.value, report.mime_type, report.coverage.pages, now, report.job_id),
                )
                for p in report.pages:
                    cur.execute(
                        """
                        INSERT INTO pages (
                            job_id, page_number, page_type, width, height,
                            labels_json, quality_score, failed, error
                        ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
                        ON CONFLICT (job_id, page_number) DO UPDATE SET
                            page_type = EXCLUDED.page_type,
                            width = EXCLUDED.width,
                            height = EXCLUDED.height,
                            labels_json = EXCLUDED.labels_json,
                            quality_score = EXCLUDED.quality_score,
                            failed = EXCLUDED.failed,
                            error = EXCLUDED.error
                        """,
                        (
                            report.job_id, p.page, p.page_type.value, p.width, p.height,
                            json.dumps([lbl.value for lbl in p.labels]),
                            p.quality_score, bool(p.failed), p.error,
                        ),
                    )
                for r in report.rule_results:
                    cur.execute(
                        """
                        INSERT INTO rule_runs (
                            job_id, page_number, input_hash, rule_id, stage,
                            plugin_id, plugin_version, config_hash, status, result_json, created_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                        ON CONFLICT (job_id, page_number, input_hash, rule_id, plugin_version, config_hash)
                        DO NOTHING
                        """,
                        (
                            report.job_id, r.page, input_hash, r.rule_id, r.stage,
                            r.plugin_id, r.plugin_version, cfg_hash, r.status.value,
                            r.model_dump_json(), now,
                        ),
                    )
                cur.execute("DELETE FROM findings WHERE job_id = %s", (report.job_id,))
                for f in report.findings:
                    cur.execute(
                        """
                        INSERT INTO findings (
                            job_id, page_number, field, bbox_json, rules_json,
                            severity, alternative, summary
                        ) VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s)
                        """,
                        (
                            report.job_id, f.page, f.field,
                            json.dumps(f.bbox), json.dumps(f.rules),
                            f.severity, f.alternative, f.summary,
                        ),
                    )
                cur.execute(
                    """
                    INSERT INTO reports (job_id, origin, capture_path, content, report_json, created_at)
                    VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (job_id) DO UPDATE SET
                        origin = EXCLUDED.origin,
                        capture_path = EXCLUDED.capture_path,
                        content = EXCLUDED.content,
                        report_json = EXCLUDED.report_json,
                        created_at = EXCLUDED.created_at
                    """,
                    (
                        report.job_id, report.origin.value, report.capture_path.value,
                        report.content.value, report.model_dump_json(), now,
                    ),
                )
                if report.versions:
                    cur.execute(
                        """
                        INSERT INTO versions (
                            job_id, pipeline_version, policy_version, profile_id,
                            config_hash, tools_json, created_at
                        ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)
                        ON CONFLICT (job_id) DO UPDATE SET
                            pipeline_version = EXCLUDED.pipeline_version,
                            policy_version = EXCLUDED.policy_version,
                            profile_id = EXCLUDED.profile_id,
                            config_hash = EXCLUDED.config_hash,
                            tools_json = EXCLUDED.tools_json,
                            created_at = EXCLUDED.created_at
                        """,
                        (
                            report.job_id, report.versions.pipeline, report.versions.policy,
                            report.versions.profile_id, report.versions.config_hash,
                            json.dumps(report.versions.tools), now,
                        ),
                    )
                cur.execute("UPDATE outbox SET dispatched = TRUE WHERE job_id = %s", (report.job_id,))
            conn.commit()

    def get_report(self, job_id: str) -> Optional[ForensicReport]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT report_json FROM reports WHERE job_id = %s", (job_id,))
                row = cur.fetchone()
                if not row:
                    return None
                raw = row["report_json"]
                if isinstance(raw, dict):
                    return ForensicReport.model_validate(raw)
                return ForensicReport.model_validate_json(raw)

    def list_recent_jobs(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM jobs ORDER BY received_at DESC LIMIT %s",
                    (limit,),
                )
                return [dict(r) for r in cur.fetchall()]


def build_database(settings: Any):
    """Factory that selects PostgresForensicDatabase when DATABASE_URL is PostgreSQL, else SQLite."""
    db_url = getattr(settings, "database_url", "") or ""
    if db_url.startswith(("postgresql://", "postgres://")):
        return PostgresForensicDatabase(db_url)
    return ForensicDatabase(settings.db_path)
