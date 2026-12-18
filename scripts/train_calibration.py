#!/usr/bin/env python3
"""Train a pilot CalibrationModel JSON artifact from persisted expert_feedback rows."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from docforensics.pipeline.calibration import CalibrationModel, CalibrationProfile
from docforensics.storage.database import ForensicDatabase


def fit_logistic(X: np.ndarray, y: np.ndarray, lr: float = 0.05, steps: int = 800) -> np.ndarray:
    w = np.zeros(X.shape[1], dtype=np.float64)
    for _ in range(steps):
        z = np.clip(X @ w, -20.0, 20.0)
        p = 1.0 / (1.0 + np.exp(-z))
        grad = (X.T @ (p - y)) / max(1, len(y))
        w -= lr * grad
    return w


def main() -> None:
    parser = argparse.ArgumentParser(description="Train pilot probability calibration model from expert feedback")
    parser.add_argument("--db", type=Path, default=Path("./data/docforensics.db"))
    parser.add_argument("--out", type=Path, default=Path("./config/calibration_pilot.json"))
    parser.add_argument("--min-samples", type=int, default=20)
    args = parser.parse_args()

    db = ForensicDatabase(args.db)
    rows = db.list_feedback(limit=5000)
    labeled = [r for r in rows if r["verdict"] in ("confirmed_tampering", "false_positive")]
    if len(labeled) < args.min_samples:
        print(f"Not enough labeled samples ({len(labeled)} < {args.min_samples}); keeping uncalibrated.")
        CalibrationModel(calibrated=False).save(args.out)
        return

    feats, targets = [], []
    for r in labeled:
        rep = db.get_report(r["job_id"])
        if rep is None:
            continue
        n_high = sum(1 for f in rep.findings if f.severity == "high")
        n_mod = sum(1 for f in rep.findings if f.severity == "moderate")
        fams = len({rid.split("-")[0] for f in rep.findings for rid in f.rules})
        feats.append([1.0, float(n_high), float(n_mod), float(fams)])
        targets.append(1.0 if r["verdict"] == "confirmed_tampering" else 0.0)

    X = np.asarray(feats, dtype=np.float64)
    y = np.asarray(targets, dtype=np.float64)
    w = fit_logistic(X, y)
    model = CalibrationModel(
        version=f"pilot-cal-n{len(targets)}",
        calibrated=True,
        default_profile=CalibrationProfile(
            intercept=round(float(w[0]), 4),
            w_high=round(float(w[1]), 4),
            w_moderate=round(float(w[2]), 4),
            w_families=round(float(w[3]), 4),
        ),
    )
    model.save(args.out)
    print(f"Saved calibrated model ({model.version}) to {args.out}")


if __name__ == "__main__":
    main()
