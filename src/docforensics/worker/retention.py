"""Automated Retention & Lifecycle Cleanup Worker (Section 2 compliance)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List


class RetentionCleaner:
    """Deletes expired jobs, DB rows, and immutable/derivative storage objects older than retention_days."""

    def __init__(self, db: Any, store: Any, *, retention_days: int = 30) -> None:
        self.db = db
        self.store = store
        self.retention_days = max(1, int(retention_days))

    def purge_expired(self, *, now: datetime | None = None) -> Dict[str, Any]:
        ref_now = now or datetime.now(timezone.utc)
        cutoff = (ref_now - timedelta(days=self.retention_days)).isoformat()
        expired_ids: List[str] = self.db.list_expired_job_ids(cutoff)
        purged = 0
        for jid in expired_ids:
            try:
                self.store.delete_job_objects(jid)
            except Exception:
                pass
            self.db.delete_job_cascade(jid)
            purged += 1
        return {
            "cutoff_iso": cutoff,
            "retention_days": self.retention_days,
            "expired_found": len(expired_ids),
            "purged": purged,
        }
