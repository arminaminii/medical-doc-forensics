"""Local immutable object store with separate originals, derivatives, and quarantine."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
from pathlib import Path

from .base import ObjectStore

_SAFE_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]{1,128}$")


class LocalObjectStore(ObjectStore):
    """Stores originals read-only, derivatives per job, and quarantined files separately."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.originals_dir = self.root / "originals"
        self.derivatives_dir = self.root / "derivatives"
        self.quarantine_dir = self.root / "quarantine"
        for d in (self.originals_dir, self.derivatives_dir, self.quarantine_dir):
            d.mkdir(parents=True, exist_ok=True)

    def _safe_job_dir(self, base: Path, job_id: str) -> Path:
        if not _SAFE_NAME_RE.match(job_id):
            raise ValueError(f"Unsafe job_id: {job_id!r}")
        p = (base / job_id).resolve()
        if not str(p).startswith(str(base.resolve())):
            raise ValueError("Path traversal blocked")
        p.mkdir(parents=True, exist_ok=True)
        return p

    def save_original(self, job_id: str, data: bytes, safe_ext: str) -> tuple[str, str]:
        sha256 = hashlib.sha256(data).hexdigest()
        job_dir = self._safe_job_dir(self.originals_dir, job_id)
        ext = safe_ext if safe_ext.startswith(".") else ""
        filename = f"original_{sha256[:16]}{ext}"
        target = job_dir / filename
        if not target.exists():
            tmp = job_dir / f".tmp_{os.getpid()}_{filename}"
            tmp.write_bytes(data)
            tmp.replace(target)
            # Mark read-only to guarantee immutability (Section 6)
            os.chmod(target, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        return f"originals/{job_id}/{filename}", sha256

    def get_original_path(self, object_key: str) -> Path:
        target = (self.root / object_key).resolve()
        if not str(target).startswith(str(self.root)):
            raise ValueError("Path traversal blocked")
        return target

    def read_original(self, object_key: str) -> bytes:
        return self.get_original_path(object_key).read_bytes()

    def quarantine_original(self, job_id: str, object_key: str) -> str:
        src = self.get_original_path(object_key)
        q_dir = self._safe_job_dir(self.quarantine_dir, job_id)
        dst = q_dir / src.name
        if src.exists():
            shutil.copy2(src, dst)
            try:
                os.chmod(src, stat.S_IWUSR | stat.S_IRUSR)
                src.unlink()
            except OSError:
                pass
        return f"quarantine/{job_id}/{dst.name}"

    def save_derivative(self, job_id: str, name: str, data: bytes) -> str:
        if not _SAFE_NAME_RE.match(name):
            raise ValueError(f"Unsafe derivative name: {name!r}")
        d_dir = self._safe_job_dir(self.derivatives_dir, job_id)
        target = d_dir / name
        target.write_bytes(data)
        return f"derivatives/{job_id}/{name}"

    def read_derivative(self, job_id: str, name: str) -> bytes:
        if not _SAFE_NAME_RE.match(name):
            raise ValueError(f"Unsafe derivative name: {name!r}")
        target = (self.derivatives_dir / job_id / name).resolve()
        if not str(target).startswith(str(self.derivatives_dir.resolve())):
            raise ValueError("Path traversal blocked")
        if not target.exists():
            raise FileNotFoundError(name)
        return target.read_bytes()

    def delete_job_objects(self, job_id: str) -> None:
        for base in (self.originals_dir, self.derivatives_dir, self.quarantine_dir):
            d = base / job_id
            if d.exists():
                for root_p, _, files in os.walk(d):
                    for fn in files:
                        p = Path(root_p) / fn
                        try:
                            os.chmod(p, stat.S_IWUSR | stat.S_IRUSR)
                        except OSError:
                            pass
                shutil.rmtree(d, ignore_errors=True)
