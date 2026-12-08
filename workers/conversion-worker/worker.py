"""Conversion worker.

Synchronous processing for Phase 1+2, plus an in-memory queue fallback.

There is no Redis in this VM, so background work uses a stdlib
``queue.Queue`` + a daemon thread instead of a Redis-backed queue
(Celery/RQ). The queue is in-process only: jobs do not survive a restart.
When Redis becomes available, swap ``enqueue`` for the Redis producer
without changing the ``process_job`` signature.
"""

from __future__ import annotations

import queue
import threading
from pathlib import Path

from conversion_router.router import route
from conversion_types.types import ConversionOptions


def process_job(input_path: str | Path, source_format: str, target_format: str,
                output_dir: str | Path, original_filename: str = "file",
                options: ConversionOptions | None = None):
    """Run one conversion synchronously; returns a ConversionResult."""
    return route(source_format, target_format, input_path, output_dir,
                 original_filename, options)


# ---- In-memory queue (Redis fallback) ---------------------------------------

_job_queue: queue.Queue = queue.Queue()
_worker_thread: threading.Thread | None = None


def enqueue(job: dict) -> None:
    """Enqueue a job dict; the worker thread processes it with process_job."""
    _job_queue.put(job)


def _worker_loop() -> None:
    while True:
        job = _job_queue.get()
        try:
            result = process_job(
                job["input_path"], job["source_format"], job["target_format"],
                job["output_dir"], job.get("original_filename", "file"),
                job.get("options"),
            )
            cb = job.get("on_complete")
            if cb:
                cb(job, result, None)
        except Exception as exc:  # noqa: BLE001 - report via callback
            cb = job.get("on_complete")
            if cb:
                cb(job, None, exc)
        finally:
            _job_queue.task_done()


def start_worker() -> threading.Thread:
    global _worker_thread
    if _worker_thread is None or not _worker_thread.is_alive():
        _worker_thread = threading.Thread(target=_worker_loop, daemon=True, name="conversion-worker")
        _worker_thread.start()
    return _worker_thread
