"""Upload handling shared by the routers: validate, store, record."""

from __future__ import annotations

from pathlib import Path

from fastapi import UploadFile

from packages.shared.magic import MIME_TYPES
from packages.shared.storage import internal_path, new_file_id, safe_basename, uploads_dir
from packages.validators.files import UploadValidationError, validate_upload

from . import db


async def store_upload(file: UploadFile) -> dict:
    """Read, validate and store one uploaded file.

    Returns {"file_id", "original_filename", "size_bytes", "mime_type",
    "source_format", "storage_path"}. Raises UploadValidationError.
    """
    data = await file.read()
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


def job_view(job: dict) -> dict:
    out = get_output_for_job(job["id"]) if job else None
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


def get_output_for_job(job_id: str) -> dict | None:
    return db.get_output_file_for_job(job_id)
