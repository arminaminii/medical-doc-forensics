"""Celery + RabbitMQ queue configuration with isolated decode/cpu/pdf/gpu queues (Section 2 & 10)."""

from __future__ import annotations

from ..config import get_settings

settings = get_settings()

try:
    from celery import Celery  # type: ignore
    from kombu import Queue  # type: ignore

    celery_app = Celery(
        "docforensics",
        broker=settings.broker_url,
        backend=settings.redis_url,
        include=["docforensics.worker.tasks"],
    )
    celery_app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        task_acks_late=True,  # ACK only after durable DB commit (Section 2)
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,  # Fair page/file scheduling
        task_default_queue="cpu",
        task_queues=(
            Queue("decode"),
            Queue("cpu"),
            Queue("pdf"),
            Queue("gpu"),
            Queue("dlq"),
        ),
        task_routes={
            "docforensics.worker.tasks.run_job_task": {"queue": "cpu"},
        },
        broker_connection_retry_on_startup=True,
    )
except ImportError:  # pragma: no cover
    celery_app = None

if celery_app is not None:
    celery_app.conf.beat_schedule = {
        "outbox-relay-every-10s": {
            "task": "docforensics.outbox_relay",
            "schedule": 10.0,
        },
        "retention-cleanup-daily": {
            "task": "docforensics.retention_cleanup",
            "schedule": 86400.0,
        },
    }
