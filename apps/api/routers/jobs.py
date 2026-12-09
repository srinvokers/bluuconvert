"""Job queue: list conversion jobs (newest first)."""

from __future__ import annotations

from enum import Enum

from fastapi import APIRouter, Query

from ..services import db
from ..services.uploads import job_views

router = APIRouter()


class JobStatus(str, Enum):
    pending = "pending"
    processing = "processing"
    completed = "completed"
    failed = "failed"


@router.get("/conversions")
def list_conversions(
    status: JobStatus | None = Query(default=None),
    limit: int = Query(default=50),
    offset: int = Query(default=0),
):
    """List jobs, newest first.

    Invalid ``status`` -> 422 (FastAPI enum validation). ``limit`` is
    clamped to 1..100 and ``offset`` to >= 0; the response echoes the
    effective values. ``total`` counts all jobs matching the filter.
    Output files for the whole page are fetched in one query
    (``job_views``), not one per job.
    """
    limit = max(1, min(100, limit))
    offset = max(0, offset)
    status_value = status.value if status is not None else None
    jobs = db.list_jobs(status=status_value, limit=limit, offset=offset)
    total = db.count_jobs(status=status_value)
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "jobs": job_views(jobs),
    }
