"""Initial Section 10 schema (jobs, outbox, artifacts, pages, features, rule_runs, findings, reports, versions).

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-18
"""

from __future__ import annotations

from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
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
        CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
        CREATE INDEX IF NOT EXISTS idx_jobs_received_at ON jobs(received_at DESC);

        CREATE TABLE IF NOT EXISTS outbox (
            id BIGSERIAL PRIMARY KEY,
            job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
            event_type TEXT NOT NULL,
            payload_json JSONB NOT NULL,
            dispatched BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_outbox_pending ON outbox(dispatched) WHERE dispatched = FALSE;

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
        CREATE INDEX IF NOT EXISTS idx_rule_runs_job_rule ON rule_runs(job_id, rule_id);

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
    )


def downgrade() -> None:
    for tbl in (
        "versions", "reports", "findings", "rule_runs",
        "features", "pages", "artifacts", "outbox", "jobs",
    ):
        op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE;")
