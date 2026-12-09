"""Batch conversions: convert many files to one target format.

``POST /api/v1/conversions/batch`` accepts multiple files plus one
``target_format`` (and the same optional ``quality``/``width``/``height``/
``pages`` fields as the single conversion). Each file is validated and
stored with the same :func:`store_upload` used by single uploads, gets
its own SQLite job row, and is converted with the same :func:`route`
used by single conversions; conversions run in a threadpool
(:func:`asyncio.to_thread`) so a slow file (OCR, LibreOffice) does not
block the event loop.

Per-file failure semantics (deliberate, and the reason this endpoint
exists): a file that fails validation or conversion is recorded as a
``failed`` job with its error message and listed in the response — it
never silently disappears and never aborts the other files. If at
least one file succeeds the response is 200 with a ZIP of all
successful outputs. If every file fails the response is an error
status (501 when every failure is "not available in this deployment",
otherwise 422) with the same per-file ``results`` list in the body.
"""

from __future__ import annotations

import asyncio
import logging
import zipfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from conversion_router.router import route
from conversion_types.types import ConversionError, ConversionNotSupported, ConversionOptions
from packages.shared.storage import new_file_id, outputs_dir
from packages.validators.files import MAX_TOTAL_INPUT_BYTES, UploadValidationError

from ..services import db
from ..services.rate_limit import CONVERSION_SEMAPHORE
from ..services.uploads import (
    job_view,
    output_download_url,
    record_output,
    store_upload,
    upload_spool_size,
)

router = APIRouter()

logger = logging.getLogger(__name__)

# At most 10 files per batch (H2): an unbounded batch is an unbounded
# pile of concurrent conversions and stored uploads.
MAX_BATCH_FILES = 10


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _options(quality=None, width=None, height=None, pages=None) -> ConversionOptions:
    return ConversionOptions(
        quality=quality, width=width, height=height, pages=pages
    )


def _claimed_format(filename: str) -> str:
    """Best-effort source format for a file that failed validation.

    Validation failed before the format could be detected from magic
    bytes, so the claimed extension is recorded (``"unknown"`` when
    there is none) — never a guessed detection.
    """
    name = (filename or "").rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else "unknown"


def _fail_job(job_id: str, error_message: str) -> None:
    db.update_job(job_id, status="failed", error_message=error_message,
                  completed_at=_utcnow())


def _total_size_exceeded(total: int) -> HTTPException:
    return HTTPException(
        status_code=413,
        detail=(
            f"batch total input size {total} bytes exceeds the "
            f"{MAX_TOTAL_INPUT_BYTES} bytes limit"
        ),
    )


async def _convert_one_limited(job_id: str, stored: dict, target_format: str,
                               options: ConversionOptions) -> dict:
    """Run one batch conversion in a threadpool, holding a slot (H2)."""
    async with CONVERSION_SEMAPHORE:
        return await asyncio.to_thread(
            _convert_one, job_id, stored, target_format, options
        )


def _convert_one(job_id: str, stored: dict, target_format: str,
                 options: ConversionOptions) -> dict:
    """Convert one stored file (runs in a threadpool thread).

    Returns a per-file result dict. Never raises: every failure is
    recorded on the job row and reported in the result.
    """
    db.update_job(job_id, status="processing")
    try:
        result = route(
            stored["source_format"], target_format, stored["storage_path"],
            outputs_dir(), stored["original_filename"], options,
        )
    except ConversionNotSupported as exc:
        _fail_job(job_id, str(exc))
        return {"job_id": job_id, "status": "failed", "error": str(exc),
                "unsupported": True}
    except ConversionError as exc:
        _fail_job(job_id, str(exc))
        return {"job_id": job_id, "status": "failed", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - record, don't abort the batch
        # Unexpected library failure: the exception string can contain
        # temp paths / subprocess stderr, so log it server-side and
        # report only a generic message to the client (M6).
        logger.exception("batch conversion failed for job %s", job_id)
        _fail_job(job_id, "conversion failed")
        return {"job_id": job_id, "status": "failed",
                "error": "conversion failed"}
    out_path = Path(result.output_path)
    record_output(out_path.stem, job_id, out_path, result.output_filename,
                  result.mime_type)
    db.update_job(job_id, status="completed", engine=result.engine,
                  completed_at=_utcnow())
    view = job_view(db.get_job(job_id))
    entry = {
        "job_id": job_id,
        "status": "completed",
        "output_filename": result.output_filename,
        "download_url": view.get("download_url"),
    }
    if result.warning:
        entry["warning"] = result.warning
    return entry


def _dedupe(names: list[str]) -> list[str]:
    """De-duplicate ZIP entry names, preserving order.

    Two inputs can legitimately produce the same output name (e.g.
    ``sample.pdf`` and ``sample.docx`` both become ``sample.txt``);
    later duplicates get ``" (2)"``, ``" (3)"``, ... before the suffix.
    """
    seen: dict[str, int] = {}
    out: list[str] = []
    for name in names:
        if name not in seen:
            seen[name] = 1
            out.append(name)
            continue
        seen[name] += 1
        stem = Path(name).stem
        suffix = Path(name).suffix
        out.append(f"{stem} ({seen[name]}){suffix}")
    return out


def _build_zip(succeeded: list[dict]) -> dict:
    """ZIP all successful outputs; register it as a downloadable file.

    Returns ``{"file_id", "filename", "download_url"}``.
    """
    zip_id = new_file_id()
    zip_filename = f"openconvert-batch-{zip_id[:8]}.zip"
    zip_path = outputs_dir() / f"{zip_id}.zip"
    names = _dedupe([r["output_filename"] for r in succeeded])
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for entry, name in zip(succeeded, names):
            row = db.get_output_file_for_job(entry["job_id"])
            zf.write(row["output_storage_path"], arcname=name)
    record_output(zip_id, None, zip_path, zip_filename, "application/zip")
    return {
        "file_id": zip_id,
        "filename": zip_filename,
        "download_url": output_download_url(zip_id),
    }


@router.post("/conversions/batch")
async def create_batch_conversion(
    files: list[UploadFile] = File(...),
    target_format: str = Form(...),
    quality: int | None = Form(None),
    width: int | None = Form(None),
    height: int | None = Form(None),
    pages: str | None = Form(None),
):
    if not files:
        raise HTTPException(status_code=422, detail="at least one file is required")
    if len(files) > MAX_BATCH_FILES:
        raise HTTPException(
            status_code=422,
            detail=f"batch is limited to {MAX_BATCH_FILES} files, got {len(files)}",
        )
    target_format = target_format.lower().strip()
    if target_format == "jpeg":
        target_format = "jpg"
    options = _options(quality, width, height, pages)

    # Total-size quota (M4): per-file uploads are already capped at
    # 25 MB each, but 10 files is 250 MB of input for one request.
    # Pre-check from the spool sizes before anything is stored; the
    # authoritative check on stored sizes follows stage 1 (a spool
    # size of 0 means "unknown", so the pre-check is skipped then).
    spool_sizes = [upload_spool_size(f) for f in files]
    if spool_sizes and all(s > 0 for s in spool_sizes) and sum(spool_sizes) > MAX_TOTAL_INPUT_BYTES:
        raise _total_size_exceeded(sum(spool_sizes))

    # Stage 1 — validate + store every file with the same checks as a
    # single upload. A validation failure still gets a failed job row
    # (claimed extension as source format; the file was never stored).
    # The upload size is read from the spool (seek/tell), never by
    # buffering the whole body into RAM (H5).
    staged: list[dict] = []
    for upload in files:
        original = upload.filename or "file"
        size = upload_spool_size(upload)
        job_id = new_file_id()
        try:
            stored = await store_upload(upload)
        except UploadValidationError as exc:
            db.create_job(job_id, original, _claimed_format(original),
                          target_format, size)
            _fail_job(job_id, str(exc))
            staged.append({
                "original_filename": original, "job_id": job_id,
                "status": "failed", "error": str(exc),
            })
            continue
        db.create_job(job_id, stored["original_filename"],
                      stored["source_format"], target_format,
                      stored["size_bytes"], options=asdict(options))
        db.set_file_job(stored["file_id"], job_id)
        staged.append({
            "original_filename": stored["original_filename"],
            "job_id": job_id, "stored": stored,
        })

    # Authoritative total-size check on the stored sizes (M4). Over
    # the cap the whole batch is rejected before any conversion runs;
    # the staged jobs are recorded as failed with the quota message.
    total_stored = sum(s["stored"]["size_bytes"] for s in staged if "stored" in s)
    if total_stored > MAX_TOTAL_INPUT_BYTES:
        detail = (
            f"batch total input size {total_stored} bytes exceeds the "
            f"{MAX_TOTAL_INPUT_BYTES} bytes limit"
        )
        results = []
        for s in staged:
            if "stored" in s:
                _fail_job(s["job_id"], detail)
                results.append({
                    "original_filename": s["original_filename"],
                    "job_id": s["job_id"], "status": "failed", "error": detail,
                })
            else:
                results.append({k: v for k, v in s.items()})
        return JSONResponse(
            status_code=413,
            content={"detail": detail, "results": results,
                     "succeeded": 0, "failed": len(results)},
        )

    # Stage 2 — convert the stored files concurrently in a threadpool,
    # capped at MAX_CONCURRENT_CONVERSIONS at once (H2). Each
    # conversion records its own outcome; one failure never aborts
    # the rest.
    to_convert = [s for s in staged if "stored" in s]
    converted = await asyncio.gather(*(
        _convert_one_limited(s["job_id"], s["stored"], target_format, options)
        for s in to_convert
    ))
    by_job = {c["job_id"]: c for c in converted}
    results: list[dict] = []
    for s in staged:
        if "stored" in s:
            entry = dict(by_job[s["job_id"]])
            entry["original_filename"] = s["original_filename"]
            results.append(entry)
        else:
            results.append({k: v for k, v in s.items()})

    succeeded = [r for r in results if r["status"] == "completed"]
    failed = [r for r in results if r["status"] == "failed"]
    if not succeeded:
        # Every file failed: error status, still with per-file results.
        # 501 only when every failure is "not available in this
        # deployment" (e.g. a missing engine); otherwise 422.
        status = 501 if failed and all(r.get("unsupported") for r in failed) else 422
        detail = "; ".join(
            f"{r['original_filename']}: {r['error']}" for r in failed
        )
        return JSONResponse(
            status_code=status,
            content={"detail": detail, "results": results,
                     "succeeded": 0, "failed": len(failed)},
        )
    zip_info = _build_zip(succeeded)
    return {
        "target_format": target_format,
        "succeeded": len(succeeded),
        "failed": len(failed),
        "results": results,
        "zip_file_id": zip_info["file_id"],
        "zip_filename": zip_info["filename"],
        "zip_download_url": zip_info["download_url"],
    }
