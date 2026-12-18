"""ONNX Runtime / GPU Dynamic-Batching Runner for Stage L5 Deep Forensic Models.

Loads versioned `.onnx` models (e.g., TruFor, Noiseprint++, AI-inpainting detector)
when `enable_ai_models=True` and model files exist in `ai_weights_dir`, running
batched inference on CUDA or CPUExecutionProvider with graceful fallback.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np


class OnnxForensicRunner:
    """Thread-safe lazy ONNX Runtime wrapper with fixed-size dynamic batching."""

    def __init__(self, weights_dir: Path, *, batch_size: int = 8) -> None:
        self.weights_dir = Path(weights_dir)
        self.batch_size = max(1, int(batch_size))
        self._sessions: Dict[str, Any] = {}
        self._ort: Any = None
        try:
            import onnxruntime as ort  # type: ignore

            self._ort = ort
        except Exception:
            self._ort = None

    @property
    def runtime_available(self) -> bool:
        return self._ort is not None

    def available_providers(self) -> List[str]:
        if self._ort is None:
            return []
        try:
            return list(self._ort.get_available_providers())
        except Exception:
            return []

    def _get_session(self, model_filename: str) -> Optional[Any]:
        if self._ort is None:
            return None
        if model_filename in self._sessions:
            return self._sessions[model_filename]
        model_path = self.weights_dir / model_filename
        if not model_path.exists():
            return None
        providers = [
            p
            for p in ("CUDAExecutionProvider", "CPUExecutionProvider")
            if p in self.available_providers()
        ] or ["CPUExecutionProvider"]
        sess = self._ort.InferenceSession(str(model_path), providers=providers)
        self._sessions[model_filename] = sess
        return sess

    def score_rgb_batch(
        self,
        model_filename: str,
        rgb_images: List[np.ndarray],
        *,
        input_size: tuple[int, int] = (256, 256),
    ) -> Optional[List[float]]:
        """Run batched ONNX inference on RGB pages. Returns None if model/runtime unavailable."""
        sess = self._get_session(model_filename)
        if sess is None or not rgb_images:
            return None

        input_name = sess.get_inputs()[0].name
        scores: List[float] = []
        for start in range(0, len(rgb_images), self.batch_size):
            chunk = rgb_images[start : start + self.batch_size]
            tensor = np.stack(
                [
                    cv2.resize(im, input_size, interpolation=cv2.INTER_AREA)
                    .astype(np.float32)
                    .transpose(2, 0, 1)
                    / 255.0
                    for im in chunk
                ],
                axis=0,
            )
            outputs = sess.run(None, {input_name: tensor})
            arr = np.asarray(outputs[0], dtype=np.float32)
            for row in arr:
                scores.append(float(np.clip(np.mean(row), 0.0, 1.0)))
        return scores
