"""Conversion jobs: create (synchronous), get, retry, delete."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, UploadFile

from conversion_router.router import route
from conversion_types.types import ConversionError, ConversionNotSupported, ConversionOptions
from packages.shared.storage import new_file_id, outputs_dir
from packages.validators.files import UploadValidationError

from ..services import db
from ..services.rate_limit import CONVERSION_SEMAPHORE, run_in_conversion_slot
from ..services.uploads import job_view, output_download_url, record_output, store_upload

router = APIRouter()

logger = logging.getLogger(__name__)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _options(quality=None, width=None, height=None, pages=None) -> ConversionOptions:
    return ConversionOptions(
        quality=quality, width=width, height=height, pages=pages
    )


def _run(job_id: str, stored: dict, target_format: str, options: ConversionOptions) -> dict:
    """Run the conversion, persist the outcome, return the job view."""
    db.update_job(job_id, status="processing")
    try:
        result = route(
            stored["source_format"], target_format, stored["storage_path"],
            outputs_dir(), stored["original_filename"], options,
        )
    except ConversionNotSupported as exc:
        db.update_job(job_id, status="failed", error_message=str(exc), completed_at=_utcnow())
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except ConversionError as exc:
        db.update_job(job_id, status="failed", error_message=str(exc), completed_at=_utcnow())
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - surface as failed job
        # Unexpected library failure: the exception string can contain
        # temp paths / subprocess stderr, so log it server-side and
        # return only a generic message to the client (M6).
        logger.exception("conversion failed for job %s", job_id)
        db.update_job(job_id, status="failed", error_message="conversion failed",
                      completed_at=_utcnow())
        raise HTTPException(status_code=500, detail="conversion failed") from exc
    out_path = Path(result.output_path)
    record_output(out_path.stem, job_id, out_path, result.output_filename, result.mime_type)
    db.update_job(job_id, status="completed", engine=result.engine, completed_at=_utcnow())
    view = job_view(db.get_job(job_id))
    view["warning"] = result.warning
    view["extra"] = result.extra
    return view


@router.post("/conversions")
async def create_conversion(
    file: UploadFile,
    target_format: str = Form(...),
    quality: int | None = Form(None),
    width: int | None = Form(None),
    height: int | None = Form(None),
    pages: str | None = Form(None),
):
    target_format = target_format.lower().strip()
    if target_format == "jpeg":
        target_format = "jpg"
    try:
        stored = await store_upload(file)
    except UploadValidationError as exc:
        raise HTTPException(
            status_code=getattr(exc, "status_code", 422), detail=str(exc)
        ) from exc
    job_id = new_file_id()
    options = _options(quality, width, height, pages)
    db.create_job(job_id, stored["original_filename"], stored["source_format"],
                  target_format, stored["size_bytes"], options=asdict(options))
    db.set_file_job(stored["file_id"], job_id)
    # _run is synchronous CPU-bound work (incl. OCR); run it in a
    # threadpool holding a conversion slot so the event loop stays
    # responsive and at most 4 conversions run at once (H2).
    async with CONVERSION_SEMAPHORE:
        return await asyncio.to_thread(
            _run, job_id, stored, target_format, options
        )


@router.get("/conversions/{job_id}")
def get_conversion(job_id: str):
    job = db.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job_view(job)


@router.post("/conversions/{job_id}/retry")
async def retry_conversion(job_id: str):
    job = db.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    stored = db.get_input_file_for_job(job_id)
    if stored is None or not Path(stored["input_storage_path"]).is_file():
        raise HTTPException(status_code=410, detail="original upload expired or removed")
    stored_view = {
        "source_format": job["source_format"],
        "storage_path": stored["input_storage_path"],
        "original_filename": job["original_filename"],
    }
    # Re-run with the options the job was created with (quality /
    # width / height / pages), not defaults: a retry of a resized
    # conversion used to silently drop the resize. Jobs created
    # before options were stored have no row value and fall back
    # to defaults.
    options = _stored_options(job)
    # Same as create: the conversion is synchronous CPU-bound work
    # (up to a 60s OCR / 120s LibreOffice job), so run it in a
    # threadpool holding a conversion slot — a retry must not bypass
    # the 4-slot limit or block the event loop.
    return await run_in_conversion_slot(
        _run, job_id, stored_view, job["target_format"], options
    )


def _stored_options(job: dict) -> ConversionOptions:
    """ConversionOptions recorded on the job row, or defaults."""
    raw = job.get("options")
    if not raw:
        return ConversionOptions()
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return ConversionOptions()
    if not isinstance(data, dict):
        return ConversionOptions()
    allowed = {"quality", "width", "height", "pages", "dpi"}
    return ConversionOptions(**{k: v for k, v in data.items() if k in allowed})


@router.delete("/conversions/{job_id}")
def delete_conversion(job_id: str):
    job = db.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    for row in (db.get_input_file_for_job(job_id), db.get_output_file_for_job(job_id)):
        if row:
            for key in ("input_storage_path", "output_storage_path"):
                p = row.get(key)
                if p:
                    try:
                        Path(p).unlink(missing_ok=True)
                    except OSError:
                        pass
    db.delete_files_for_job(job_id)
    db.delete_job(job_id)
    return {"deleted": True, "job_id": job_id}
