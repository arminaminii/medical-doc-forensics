"""Abstract object storage interface separating originals, derivatives, and quarantine."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class ObjectStore(ABC):
    @abstractmethod
    def save_original(self, job_id: str, data: bytes, safe_ext: str) -> tuple[str, str]:
        """Persist immutable original bytes. Returns (object_key, sha256)."""

    @abstractmethod
    def read_original(self, object_key: str) -> bytes:
        """Read immutable original bytes."""

    @abstractmethod
    def get_original_path(self, object_key: str) -> Path:
        """Return local read-only path to the original object."""

    @abstractmethod
    def quarantine_original(self, job_id: str, object_key: str) -> str:
        """Move or copy an unsafe file to quarantine zone."""

    @abstractmethod
    def save_derivative(self, job_id: str, name: str, data: bytes) -> str:
        """Save a derivative artifact (heatmap, overlay, revision copy) isolated from original."""

    @abstractmethod
    def read_derivative(self, job_id: str, name: str) -> bytes:
        """Read a derivative artifact belonging strictly to job_id."""

    @abstractmethod
    def delete_job_objects(self, job_id: str) -> None:
        """Delete originals and derivatives for retention compliance (Section 2)."""
