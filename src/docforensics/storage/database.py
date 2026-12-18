"""Relational persistence layer (Section 10 tables: jobs, artifacts, pages, features, rule_runs, findings, reports, versions, outbox)."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..core.enums import JobStatus
from ..core.schemas import ForensicReport, RuleResult


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE NOT NULL,
    sha256 TEXT NOT NULL,
    byte_length INTEGER NOT NULL,
    mime_type TEXT NOT NULL DEFAULT '',
    safe_ext TEXT NOT NULL DEFAULT '',
    object_key TEXT NOT NULL,
    status TEXT NOT NULL,
    pages_count INTEGER NOT NULL DEFAULT 0,
    error_reason TEXT,
    received_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    dispatched INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    page INTEGER,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    object_key TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    page_number INTEGER NOT NULL,
    page_type TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    labels_json TEXT NOT NULL,
    quality_score REAL,
    failed INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    UNIQUE(job_id, page_number)
);

CREATE TABLE IF NOT EXISTS features (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    page_number INTEGER,
    feature_name TEXT NOT NULL,
    value_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rule_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    page_number INTEGER,
    input_hash TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    stage INTEGER NOT NULL,
    plugin_id TEXT NOT NULL,
    plugin_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(job_id, page_number, input_hash, rule_id, plugin_version, config_hash)
);

CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    page_number INTEGER NOT NULL,
    field TEXT NOT NULL,
    bbox_json TEXT NOT NULL,
    rules_json TEXT NOT NULL,
    severity TEXT NOT NULL,
    alternative TEXT NOT NULL,
    summary TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    job_id TEXT PRIMARY KEY,
    origin TEXT NOT NULL,
    capture_path TEXT NOT NULL,
    content TEXT NOT NULL,
    report_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS versions (
    job_id TEXT PRIMARY KEY,
    pipeline_version TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    tools_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expert_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    verdict TEXT NOT NULL,
    reviewer_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ForensicDatabase:
    """Thread-safe SQLite repository (with PostgreSQL-compatible SQL schema)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def count_active_jobs(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM jobs WHERE status IN (?, ?, ?, ?)",
                (
                    JobStatus.RECEIVED.value,
                    JobStatus.VALIDATED.value,
                    JobStatus.PLANNED.value,
                    JobStatus.RUNNING.value,
                ),
            ).fetchone()
            return int(row["c"]) if row else 0

    def get_job_by_idempotency_key(self, key: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE idempotency_key = ?", (key,)
            ).fetchone()
            return dict(row) if row else None

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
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
    ) -> Tuple[Dict[str, Any], bool]:
        """Atomically create job + outbox record. Returns (job_dict, created)."""
        now = _utcnow_iso()
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM jobs WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if existing:
                return dict(existing), False

            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, idempotency_key, sha256, byte_length, mime_type,
                    safe_ext, object_key, status, pages_count, received_at, updated_at
                ) VALUES (?, ?, ?, ?, '', ?, ?, ?, 0, ?, ?)
                """,
                (
                    job_id,
                    idempotency_key,
                    sha256,
                    byte_length,
                    safe_ext,
                    object_key,
                    JobStatus.RECEIVED.value,
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO outbox (job_id, event_type, payload_json, created_at)
                VALUES (?, 'job.received', ?, ?)
                """,
                (job_id, json.dumps({"job_id": job_id}), now),
            )
            row = conn.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            return dict(row), True

    def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        *,
        mime_type: Optional[str] = None,
        pages_count: Optional[int] = None,
        object_key: Optional[str] = None,
        error_reason: Optional[str] = None,
    ) -> None:
        now = _utcnow_iso()
        with self._lock, self._connect() as conn:
            fields = ["status = ?", "updated_at = ?"]
            vals: List[Any] = [status.value, now]
            if mime_type is not None:
                fields.append("mime_type = ?")
                vals.append(mime_type)
            if pages_count is not None:
                fields.append("pages_count = ?")
                vals.append(pages_count)
            if object_key is not None:
                fields.append("object_key = ?")
                vals.append(object_key)
            if error_reason is not None:
                fields.append("error_reason = ?")
                vals.append(error_reason)
            vals.append(job_id)
            conn.execute(
                f"UPDATE jobs SET {', '.join(fields)} WHERE job_id = ?", vals
            )

    def save_artifact(
        self, job_id: str, kind: str, name: str, object_key: str, page: Optional[int] = None
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO artifacts (job_id, page, kind, name, object_key, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (job_id, page, kind, name, object_key, _utcnow_iso()),
            )

    def save_report(self, report: ForensicReport, input_hash: str) -> None:
        now = _utcnow_iso()
        with self._lock, self._connect() as conn:
            # Pages
            for p in report.pages:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO pages
                    (job_id, page_number, page_type, width, height, labels_json, quality_score, failed, error)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report.job_id,
                        p.page,
                        p.page_type.value,
                        p.width,
                        p.height,
                        json.dumps([lbl.value for lbl in p.labels]),
                        p.quality_score,
                        1 if p.failed else 0,
                        p.error,
                    ),
                )

            # Rule runs (idempotent upsert)
            cfg_hash = report.versions.config_hash or "default"
            for r in report.rule_results:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO rule_runs
                    (job_id, page_number, input_hash, rule_id, stage, plugin_id,
                     plugin_version, config_hash, status, result_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report.job_id,
                        r.page if r.page is not None else 0,
                        input_hash,
                        r.rule_id,
                        r.stage,
                        r.plugin_id,
                        r.plugin_version,
                        cfg_hash,
                        r.status.value,
                        r.model_dump_json(),
                        now,
                    ),
                )

            # Findings
            conn.execute("DELETE FROM findings WHERE job_id = ?", (report.job_id,))
            for f in report.findings:
                conn.execute(
                    """
                    INSERT INTO findings
                    (job_id, page_number, field, bbox_json, rules_json, severity, alternative, summary)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report.job_id,
                        f.page,
                        f.field,
                        json.dumps(f.bbox),
                        json.dumps(f.rules),
                        f.severity,
                        f.alternative,
                        f.summary,
                    ),
                )

            # Versions
            conn.execute(
                """
                INSERT OR REPLACE INTO versions
                (job_id, pipeline_version, policy_version, profile_id, config_hash, tools_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.job_id,
                    report.versions.pipeline,
                    report.versions.policy,
                    report.versions.profile_id,
                    cfg_hash,
                    json.dumps(report.versions.tools),
                    now,
                ),
            )

            # Report
            conn.execute(
                """
                INSERT OR REPLACE INTO reports
                (job_id, origin, capture_path, content, report_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    report.job_id,
                    report.origin.value,
                    report.capture_path.value,
                    report.content.value,
                    report.model_dump_json(),
                    now,
                ),
            )

            # Mark outbox dispatched
            conn.execute(
                "UPDATE outbox SET dispatched = 1 WHERE job_id = ?", (report.job_id,)
            )

    def get_report(self, job_id: str) -> Optional[ForensicReport]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM reports WHERE job_id = ?", (job_id,)
            ).fetchone()
            if not row:
                return None
            return ForensicReport.model_validate_json(row["report_json"])

    def list_recent_jobs(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY received_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def enqueue_outbox_event(self, job_id: str, event_type: str, payload: Dict[str, Any]) -> None:
        now = _utcnow_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO outbox (job_id, event_type, payload_json, dispatched, created_at) VALUES (?, ?, ?, 0, ?)",
                (job_id, event_type, json.dumps(payload), now),
            )
            conn.commit()

    def list_pending_outbox(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM outbox WHERE dispatched = 0 ORDER BY id ASC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def mark_outbox_dispatched(self, event_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE outbox SET dispatched = 1 WHERE id = ?", (event_id,))
            conn.commit()

    def list_expired_job_ids(self, cutoff_iso: str) -> List[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT job_id FROM jobs WHERE received_at < ?",
                (cutoff_iso,),
            ).fetchall()
            return [str(r["job_id"]) for r in rows]

    def delete_job_cascade(self, job_id: str) -> None:
        with self._lock, self._connect() as conn:
            for tbl in (
                "expert_feedback", "versions", "reports", "findings",
                "rule_runs", "features", "pages", "artifacts", "outbox", "jobs",
            ):
                conn.execute(f"DELETE FROM {tbl} WHERE job_id = ?", (job_id,))
            conn.commit()

    def save_feedback(self, job_id: str, verdict: str, reviewer_note: str = "") -> Dict[str, Any]:
        now = _utcnow_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO expert_feedback (job_id, verdict, reviewer_note, created_at) VALUES (?, ?, ?, ?)",
                (job_id, verdict, reviewer_note, now),
            )
            conn.commit()
            return {
                "id": cur.lastrowid,
                "job_id": job_id,
                "verdict": verdict,
                "reviewer_note": reviewer_note,
                "created_at": now,
            }

    def list_feedback(self, job_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if job_id:
                rows = conn.execute(
                    "SELECT * FROM expert_feedback WHERE job_id = ? ORDER BY id DESC LIMIT ?",
                    (job_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM expert_feedback ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]
