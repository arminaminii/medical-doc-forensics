"""SHA-256 content-addressed report cache (Redis with automatic in-memory LRU fallback).

Accelerates duplicate document submissions across different Idempotency-Keys by
reusing deterministic ForensicReport results keyed on (sha256, pipeline, policy, profile).
"""

from __future__ import annotations

from collections import OrderedDict
from threading import Lock
from typing import Any, Optional

from ..core.schemas import ForensicReport


class ForensicCache:
    """Content-hash cache supporting Redis in production and bounded LRU in local/test mode."""

    def __init__(
        self,
        *,
        redis_url: str = "",
        ttl_seconds: int = 86400,
        max_memory_items: int = 512,
        enable_redis: bool = True,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_memory_items = max_memory_items
        self._lock = Lock()
        self._mem: OrderedDict[str, str] = OrderedDict()
        self._redis: Any = None
        self.hits = 0
        self.misses = 0

        if enable_redis and redis_url:
            try:
                import redis  # type: ignore

                client = redis.Redis.from_url(
                    redis_url,
                    socket_connect_timeout=0.5,
                    socket_timeout=0.5,
                    decode_responses=True,
                )
                client.ping()
                self._redis = client
            except Exception:
                self._redis = None

    @staticmethod
    def make_key(
        sha256: str,
        *,
        pipeline_version: str,
        policy_version: str,
        profile_id: str,
        early_exit: bool = False,
    ) -> str:
        mode = "fast" if early_exit else "full"
        return f"docforensics:report:{pipeline_version}:{policy_version}:{profile_id}:{mode}:{sha256}"

    def get_report(self, key: str, *, target_job_id: str) -> Optional[ForensicReport]:
        raw: Optional[str] = None
        if self._redis is not None:
            try:
                raw = self._redis.get(key)
            except Exception:
                raw = None
        if raw is None:
            with self._lock:
                raw = self._mem.get(key)
                if raw is not None:
                    self._mem.move_to_end(key)

        if raw is None:
            self.misses += 1
            return None

        self.hits += 1
        rep = ForensicReport.model_validate_json(raw)
        # Re-bind job_id to the requesting job so each job maintains its own audit identity
        return rep.model_copy(update={"job_id": target_job_id})

    def set_report(self, key: str, report: ForensicReport) -> None:
        raw = report.model_dump_json()
        if self._redis is not None:
            try:
                self._redis.setex(key, self.ttl_seconds, raw)
            except Exception:
                pass
        with self._lock:
            self._mem[key] = raw
            self._mem.move_to_end(key)
            while len(self._mem) > self.max_memory_items:
                self._mem.popitem(last=False)

    def stats(self) -> dict[str, Any]:
        return {
            "backend": "redis+lru" if self._redis is not None else "lru",
            "hits": self.hits,
            "misses": self.misses,
            "memory_entries": len(self._mem),
        }
