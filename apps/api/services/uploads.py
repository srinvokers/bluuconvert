"""Upload handling shared by the routers: validate, store, record."""

from __future__ import annotations

from pathlib import Path

from fastapi import UploadFile

from packages.shared.magic import MAX_UPLOAD_BYTES, MIME_TYPES
from packages.shared.storage import internal_path, new_file_id, safe_basename, uploads_dir
from packages.validators.files import (
    UploadTooLargeError,
    UploadValidationError,
    validate_upload,
)

from . import db

_READ_CHUNK_BYTES = 1024 * 1024  # 1 MB


async def _read_upload_limited(file: UploadFile) -> bytes:
    """Stream an upload in chunks, aborting just past the size limit.

    The body is never read fully into RAM: reading stops as soon as
    the accumulated size passes 25 MB, so a multi-GB body is
    rejected without buffering it all (H5). Raises UploadTooLargeError
    (HTTP 413).
    """
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_UPLOAD_BYTES:
            raise UploadTooLargeError(
                f"file exceeds 25 MB limit ({total} bytes and counting)"
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def store_upload(file: UploadFile) -> dict:
    """Read, validate and store one uploaded file.

    Returns {"file_id", "original_filename", "size_bytes", "mime_type",
    "source_format", "storage_path"}. Raises UploadValidationError.
    """
    data = await _read_upload_limited(file)
    info = validate_upload(file.filename or "file", data, file.content_type)
    file_id = new_file_id()
    ext = info["source_format"]
    path = internal_path(uploads_dir(), file_id, ext)
    path.write_bytes(data)
    db.create_file(
        file_id, None, str(path), None, None,
        info["mime_type"], info["size_bytes"],
    )
    return {
        "file_id": file_id,
        "original_filename": safe_basename(file.filename or "file"),
        "size_bytes": info["size_bytes"],
        "mime_type": info["mime_type"],
        "source_format": info["source_format"],
        "storage_path": str(path),
    }


def record_output(file_id: str, job_id: str | None, output_path: Path,
                  output_filename: str, mime_type: str) -> dict:
    return db.create_file(
        file_id, job_id, None, str(output_path), output_filename,
        mime_type, output_path.stat().st_size,
    )


def output_download_url(file_id: str) -> str:
    return f"/api/v1/files/{file_id}/download"


def upload_spool_size(upload: UploadFile) -> int:
    """Best-effort uploaded size in bytes without reading the body.

    Seeks the spool to the end and back; 0 when that is unavailable
    (the stored size is authoritative once validation succeeds).
    Used for the total-size quota pre-check before files are stored.
    """
    try:
        f = upload.file
        f.seek(0, 2)
        size = f.tell()
        f.seek(0)
        return size
    except Exception:
        return 0


def job_view(job: dict) -> dict:
    out = get_output_for_job(job["id"]) if job else None
    return _job_view_with_output(job, out)


def _job_view_with_output(job: dict, out: dict | None) -> dict:
    view = {
        "id": job["id"],
        "status": job["status"],
        "source_format": job["source_format"],
        "target_format": job["target_format"],
        "engine": job["engine"],
        "original_filename": job["original_filename"],
        "error_message": job["error_message"],
        "created_at": job["created_at"],
        "completed_at": job["completed_at"],
    }
    if out:
        view["output_filename"] = out["output_filename"]
        view["download_url"] = output_download_url(out["id"])
        view["output_file_id"] = out["id"]
    else:
        view["output_filename"] = None
        view["download_url"] = None
    return view


def job_views(jobs: list[dict]) -> list[dict]:
    """Job views for a list of jobs with one output lookup (N+1 fix).

    ``job_view`` issues one DB query per job for its output file;
    this fetches all outputs in a single query instead.
    """
    outputs = db.get_output_files_for_jobs([j["id"] for j in jobs])
    return [_job_view_with_output(j, outputs.get(j["id"])) for j in jobs]


def get_output_for_job(job_id: str) -> dict | None:
    return db.get_output_file_for_job(job_id)
