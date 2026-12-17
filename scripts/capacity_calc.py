#!/usr/bin/env python3
"""Capacity & Resource Sizing Calculator (Guide.html Section 10).

Computes required page throughput, storage footprint, and intermediate float32 map RAM
for peak medical document ingestion windows.
"""

from __future__ import annotations

import argparse
import json


def compute_capacity(
    files: int = 20000,
    pages_per_file: int = 3,
    window_hours: float = 2.0,
    avg_file_mb: float = 5.0,
    map_megapixels: float = 12.0,
    maps_per_job: int = 10,
    concurrent_jobs: int = 50,
    sec_per_page_cpu: float = 1.5,
) -> dict:
    total_pages = files * pages_per_file
    window_seconds = window_hours * 3600.0
    pages_per_sec = total_pages / window_seconds
    originals_gb = (files * avg_file_mb) / 1024.0
    single_map_mb = map_megapixels * 4.0  # float32 = 4 bytes/pixel
    peak_maps_ram_gb = (single_map_mb * maps_per_job * concurrent_jobs) / 1024.0
    recommended_cpu_workers = max(1, int(round(pages_per_sec * sec_per_page_cpu * 1.35)))

    return {
        "inputs": {
            "files": files,
            "pages_per_file": pages_per_file,
            "window_hours": window_hours,
            "avg_file_mb": avg_file_mb,
            "map_megapixels": map_megapixels,
            "maps_per_job": maps_per_job,
            "concurrent_jobs": concurrent_jobs,
        },
        "metrics": {
            "total_pages": total_pages,
            "required_pages_per_second": round(pages_per_sec, 2),
            "originals_storage_gb": round(originals_gb, 2),
            "single_float32_map_mb": round(single_map_mb, 2),
            "peak_intermediate_maps_ram_gb": round(peak_maps_ram_gb, 2),
            "recommended_cpu_workers_with_35pct_headroom": recommended_cpu_workers,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Medical Doc Forensics Capacity Planner (Section 10)")
    parser.add_argument("--files", type=int, default=20000)
    parser.add_argument("--pages", type=int, default=3)
    parser.add_argument("--hours", type=float, default=2.0)
    parser.add_argument("--avg-mb", type=float, default=5.0)
    parser.add_argument("--mp", type=float, default=12.0)
    parser.add_argument("--maps", type=int, default=10)
    parser.add_argument("--concurrent", type=int, default=50)
    args = parser.parse_args()

    result = compute_capacity(
        files=args.files,
        pages_per_file=args.pages,
        window_hours=args.hours,
        avg_file_mb=args.avg_mb,
        map_megapixels=args.mp,
        maps_per_job=args.maps,
        concurrent_jobs=args.concurrent,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
