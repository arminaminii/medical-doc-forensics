"""Pilot Probability Calibration Layer (Guide Section 8 & QLT-10 / QLT-11).

Strictly returns `None` when no verified calibration artifact is loaded, ensuring
uncalibrated heuristics never masquerade as probabilities.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..core.schemas import Finding


@dataclass
class CalibrationProfile:
    intercept: float = -2.2
    w_high: float = 1.8
    w_moderate: float = 0.85
    w_families: float = 0.95


@dataclass
class CalibrationModel:
    """Versioned Platt/Logistic calibration model segmented by document type."""

    version: str = "uncalibrated"
    calibrated: bool = False
    default_profile: CalibrationProfile = field(default_factory=CalibrationProfile)
    doc_type_profiles: Dict[str, CalibrationProfile] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Optional[Path]) -> "CalibrationModel":
        if not path or not Path(path).exists():
            return cls(version="uncalibrated", calibrated=False)
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not raw.get("calibrated", False):
            return cls(version=raw.get("version", "uncalibrated"), calibrated=False)
        dp = CalibrationProfile(**raw.get("default_profile", {}))
        dtp = {
            k: CalibrationProfile(**v)
            for k, v in raw.get("doc_type_profiles", {}).items()
        }
        return cls(
            version=str(raw.get("version", "pilot-cal-v1")),
            calibrated=True,
            default_profile=dp,
            doc_type_profiles=dtp,
        )

    def predict_probability(
        self,
        findings: List[Finding],
        *,
        doc_type: str = "default",
    ) -> Optional[float]:
        """Return calibrated tampering probability in [0, 1], or None if uncalibrated."""
        if not self.calibrated:
            return None
        prof = self.doc_type_profiles.get(doc_type, self.default_profile)
        n_high = sum(1 for f in findings if f.severity == "high")
        n_mod = sum(1 for f in findings if f.severity == "moderate")
        families = {r.split("-")[0] for f in findings for r in f.rules}
        z = (
            prof.intercept
            + prof.w_high * n_high
            + prof.w_moderate * n_mod
            + prof.w_families * len(families)
        )
        prob = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, z))))
        return round(prob, 4)

    def save(self, path: Path) -> None:
        payload = {
            "version": self.version,
            "calibrated": self.calibrated,
            "default_profile": self.default_profile.__dict__,
            "doc_type_profiles": {k: v.__dict__ for k, v in self.doc_type_profiles.items()},
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
