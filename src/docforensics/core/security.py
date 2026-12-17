"""Security primitives: safe subprocess execution, filename hygiene, PII-free logging."""

from __future__ import annotations

import os
import re
import resource
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple


_SAFE_EXT_RE = re.compile(r"^\.[a-z0-9]{1,8}$")


def extract_safe_extension(filename: Optional[str]) -> str:
    """Return a sanitized lowercase extension; never use raw filename in commands."""
    if not filename:
        return ""
    ext = Path(filename).suffix.lower()
    return ext if _SAFE_EXT_RE.match(ext) else ""


def _apply_rlimits(mem_mb: int, cpu_sec: int) -> None:
    """Apply POSIX resource limits inside forked child process."""
    try:
        mem_bytes = mem_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
    except Exception:
        pass
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_sec, cpu_sec))
    except Exception:
        pass
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except Exception:
        pass


def run_sandboxed_command(
    args: List[str],
    *,
    timeout: float = 15.0,
    mem_mb: int = 512,
    cwd: Optional[Path] = None,
    env_override: Optional[Dict[str, str]] = None,
) -> Tuple[int, bytes, bytes]:
    """Execute an external parser without shell, with strict timeout & rlimits."""
    clean_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
    }
    if env_override:
        clean_env.update(env_override)

    proc = subprocess.run(
        args,
        shell=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        cwd=str(cwd) if cwd else None,
        env=clean_env,
        preexec_fn=lambda: _apply_rlimits(mem_mb, max(2, int(timeout) + 1)),
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def redact_sensitive_for_log(text: str) -> str:
    """Ensure OCR text, GPS coordinates, or tokens are never written to public logs."""
    return f"<redacted len={len(text)}>"
