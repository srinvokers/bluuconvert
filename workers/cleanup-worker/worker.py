"""Cleanup worker: delete expired uploads/outputs.

Files older than ``max_age_seconds`` (default 1 hour) are removed from
storage/uploads and storage/outputs. Intended to run on API startup and
on a periodic schedule (cron / scheduler); safe to run repeatedly.
"""

from __future__ import annotations

import time
from pathlib import Path

DEFAULT_MAX_AGE_SECONDS = 3600  # 1 hour


def purge_expired(storage_root: str | Path, max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS) -> dict:
    storage_root = Path(storage_root)
    now = time.time()
    removed: list[str] = []
    kept = 0
    for sub in ("uploads", "outputs"):
        d = storage_root / sub
        if not d.is_dir():
            continue
        for path in d.iterdir():
            if not path.is_file():
                continue
            if now - path.stat().st_mtime > max_age_seconds:
                try:
                    path.unlink()
                    removed.append(str(path))
                except OSError:
                    kept += 1
            else:
                kept += 1
    return {"removed": removed, "removed_count": len(removed), "kept": kept}


def purge_file(path: str | Path) -> bool:
    try:
        Path(path).unlink()
        return True
    except OSError:
        return False
