"""Coordinate system & reversible transform utilities (Section 6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple
import numpy as np


@dataclass
class CoordinateSpace:
    """Tracks page coordinates in original_px [x0, y0, x1, y1) and reversible transforms."""

    page: int  # 1-based
    width: int
    height: int
    rotation_deg: float = 0.0
    # 2x3 affine matrix mapping original_px -> working_px
    forward_matrix: Optional[np.ndarray] = None
    # 2x3 affine matrix mapping working_px -> original_px
    inverse_matrix: Optional[np.ndarray] = None
    # PDF-specific metadata
    pdf_width_pt: Optional[float] = None
    pdf_height_pt: Optional[float] = None
    render_scale: Optional[float] = None
    nonlinear_error_px: Optional[float] = None

    def clamp_bbox(self, bbox: Tuple[float, float, float, float]) -> Tuple[int, int, int, int]:
        x0, y0, x1, y1 = bbox
        ix0 = max(0, min(self.width, int(round(min(x0, x1)))))
        iy0 = max(0, min(self.height, int(round(min(y0, y1)))))
        ix1 = max(ix0, min(self.width, int(round(max(x0, x1)))))
        iy1 = max(iy0, min(self.height, int(round(max(y0, y1)))))
        return (ix0, iy0, ix1, iy1)

    def working_to_original_bbox(
        self, bbox: Tuple[float, float, float, float]
    ) -> Tuple[int, int, int, int]:
        if self.inverse_matrix is None:
            return self.clamp_bbox(bbox)
        x0, y0, x1, y1 = bbox
        pts = np.array(
            [[x0, y0, 1.0], [x1, y0, 1.0], [x1, y1, 1.0], [x0, y1, 1.0]],
            dtype=np.float64,
        )
        mapped = pts @ self.inverse_matrix.T
        return self.clamp_bbox(
            (
                float(mapped[:, 0].min()),
                float(mapped[:, 1].min()),
                float(mapped[:, 0].max()),
                float(mapped[:, 1].max()),
            )
        )

    def pdf_pt_to_original_px(
        self, bbox_pt: Tuple[float, float, float, float]
    ) -> Tuple[int, int, int, int]:
        scale = self.render_scale or 1.0
        x0, y0, x1, y1 = bbox_pt
        return self.clamp_bbox((x0 * scale, y0 * scale, x1 * scale, y1 * scale))

    @staticmethod
    def bbox_iou(
        a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]
    ) -> float:
        ix0 = max(a[0], b[0])
        iy0 = max(a[1], b[1])
        ix1 = min(a[2], b[2])
        iy1 = min(a[3], b[3])
        inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
        if inter == 0:
            return 0.0
        area_a = max(0, a[2] - a[0]) * max(0, a[3] - a[1])
        area_b = max(0, b[2] - b[0]) * max(0, b[3] - b[1])
        denom = area_a + area_b - inter
        return float(inter) / float(denom) if denom > 0 else 0.0
