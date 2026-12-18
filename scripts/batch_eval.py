#!/usr/bin/env python3
"""Parallel Batch Evaluation Runner for real medical document folders (flat or clean/ + tampered/).

Computes throughput, p50/p95 latency, verdict breakdown, FPR/TPR (when labeled),
and exports a per-file CSV report for pilot threshold tuning.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from docforensics.config import Settings
from docforensics.core.enums import ContentVerdict
from docforensics.pipeline.context import JobContext
from docforensics.pipeline.orchestrator import ForensicOrchestrator


SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".pdf"}


def collect_files(input_dir: Path) -> List[Tuple[Path, Optional[str]]]:
    """Collect files either from clean/+tampered/ subfolders (labeled) or recursively (unlabeled)."""
    clean_dir = input_dir / "clean"
    tampered_dir = input_dir / "tampered"
    items: List[Tuple[Path, Optional[str]]] = []
    if clean_dir.is_dir() or tampered_dir.is_dir():
        if clean_dir.is_dir():
            for p in sorted(clean_dir.rglob("*")):
                if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                    items.append((p, "clean"))
        if tampered_dir.is_dir():
            for p in sorted(tampered_dir.rglob("*")):
                if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                    items.append((p, "tampered"))
        return items

    for p in sorted(input_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            items.append((p, None))
    return items


def evaluate_directory(
    input_dir: Path,
    *,
    workers: int = 4,
    fast_path: bool = False,
    out_csv: Optional[Path] = None,
) -> Dict[str, Any]:
    files = collect_files(input_dir)
    if not files:
        return {"total_files": 0, "error": "no_supported_files_found"}

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        settings = Settings(
            storage_dir=root / "storage",
            db_path=root / "batch.db",
            enable_early_exit=fast_path,
            audit_sample_rate=0.0 if fast_path else 0.05,
        )
        orch = ForensicOrchestrator(settings)

        def _run_one(idx: int, fpath: Path, label: Optional[str]) -> Dict[str, Any]:
            t0 = time.perf_counter()
            data = fpath.read_bytes()
            ctx = JobContext(
                job_id=f"batch-{idx:05d}",
                raw_bytes=data,
                original_path=fpath,
                safe_ext=fpath.suffix.lower(),
                settings=settings,
            )
            rep = orch.run_job(ctx)
            ms = (time.perf_counter() - t0) * 1000.0
            flagged = rep.content in (ContentVerdict.SUSPICIOUS, ContentVerdict.LOCALIZED_CHANGE)
            return {
                "file": str(fpath.relative_to(input_dir)),
                "label": label or "",
                "status": rep.status.value,
                "origin": rep.origin.value,
                "capture_path": rep.capture_path.value,
                "content": rep.content.value,
                "flagged": flagged,
                "findings_count": len(rep.findings),
                "pages": rep.coverage.pages,
                "latency_ms": round(ms, 2),
            }

        t_wall0 = time.perf_counter()
        rows: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = [ex.submit(_run_one, i, fp, lbl) for i, (fp, lbl) in enumerate(files)]
            for fut in as_completed(futs):
                rows.append(fut.result())
        wall_sec = max(1e-6, time.perf_counter() - t_wall0)
        rows.sort(key=lambda r: r["file"])

        if out_csv is not None:
            out_csv.parent.mkdir(parents=True, exist_ok=True)
            with out_csv.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)

        latencies = np.asarray([r["latency_ms"] for r in rows], dtype=np.float64)
        verdict_counts: Dict[str, int] = {}
        for r in rows:
            verdict_counts[r["content"]] = verdict_counts.get(r["content"], 0) + 1

        summary: Dict[str, Any] = {
            "total_files": len(rows),
            "workers": workers,
            "fast_path": fast_path,
            "wall_seconds": round(wall_sec, 3),
            "throughput_files_per_sec": round(len(rows) / wall_sec, 2),
            "latency_p50_ms": round(float(np.percentile(latencies, 50)), 2),
            "latency_p95_ms": round(float(np.percentile(latencies, 95)), 2),
            "verdict_counts": verdict_counts,
        }

        clean_rows = [r for r in rows if r["label"] == "clean"]
        tampered_rows = [r for r in rows if r["label"] == "tampered"]
        if clean_rows or tampered_rows:
            fp = sum(1 for r in clean_rows if r["flagged"])
            tp = sum(1 for r in tampered_rows if r["flagged"])
            fn = len(tampered_rows) - tp
            summary["labeled_metrics"] = {
                "clean_count": len(clean_rows),
                "tampered_count": len(tampered_rows),
                "false_positives": fp,
                "true_positives": tp,
                "false_negatives": fn,
                "fpr": round(fp / len(clean_rows), 4) if clean_rows else None,
                "tpr": round(tp / len(tampered_rows), 4) if tampered_rows else None,
                "fnr": round(fn / len(tampered_rows), 4) if tampered_rows else None,
            }
        return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch evaluate a directory of medical documents")
    parser.add_argument("input_dir", type=Path, help="Folder containing documents (or clean/ & tampered/ subfolders)")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--fast-path", action="store_true")
    parser.add_argument("--out-csv", type=Path, default=None)
    args = parser.parse_args()

    res = evaluate_directory(
        args.input_dir,
        workers=args.workers,
        fast_path=args.fast_path,
        out_csv=args.out_csv,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
