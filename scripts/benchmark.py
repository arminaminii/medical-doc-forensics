#!/usr/bin/env python3
"""Latency & Throughput Benchmark: Full Pipeline vs Fast-Path Early-Exit vs SHA-256 Cache Hit."""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docforensics.config import Settings
from docforensics.pipeline.context import JobContext
from docforensics.pipeline.orchestrator import ForensicOrchestrator
from docforensics.storage.cache import ForensicCache
from tests import fixtures


def run_benchmark() -> dict:
    sample = fixtures.make_clean_jpeg_no_exif()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        p = root / "bench.jpg"
        p.write_bytes(sample)

        # 1. Full L0-L7 pipeline
        s_full = Settings(storage_dir=root / "s1", db_path=root / "d1.db", enable_early_exit=False)
        orch_full = ForensicOrchestrator(s_full)
        t0 = time.perf_counter()
        rep_full = orch_full.run_job(JobContext(job_id="b_full", raw_bytes=sample, original_path=p, safe_ext=".jpg", settings=s_full))
        full_ms = (time.perf_counter() - t0) * 1000.0

        # 2. Fast-Path Early-Exit pipeline (audit_sample_rate=0 for deterministic benchmark)
        s_fast = Settings(storage_dir=root / "s2", db_path=root / "d2.db", enable_early_exit=True, audit_sample_rate=0.0)
        orch_fast = ForensicOrchestrator(s_fast)
        t1 = time.perf_counter()
        rep_fast = orch_fast.run_job(JobContext(job_id="b_fast", raw_bytes=sample, original_path=p, safe_ext=".jpg", settings=s_fast))
        fast_ms = (time.perf_counter() - t1) * 1000.0

        # 3. SHA-256 Cache Hit
        cache = ForensicCache(enable_redis=False)
        ckey = cache.make_key(rep_full.sha256, pipeline_version=s_full.pipeline_version, policy_version=s_full.policy_version, profile_id=s_full.profile_id)
        cache.set_report(ckey, rep_full)
        t2 = time.perf_counter()
        _ = cache.get_report(ckey, target_job_id="b_cached")
        cache_ms = (time.perf_counter() - t2) * 1000.0

        return {
            "full_pipeline_ms": round(full_ms, 2),
            "fast_path_early_exit_ms": round(fast_ms, 2),
            "sha256_cache_hit_ms": round(cache_ms, 3),
            "fast_path_speedup_x": round(full_ms / max(0.01, fast_ms), 2),
            "fast_path_content": rep_fast.content.value,
            "full_content": rep_full.content.value,
        }


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
