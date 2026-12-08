"""File endpoints: upload, download, delete."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ..services import db
from ..services.uploads import store_upload
from packages.validators.files import UploadValidationError

router = APIRouter()


@router.post("/files/upload")
async def upload(file: UploadFile):
    try:
        stored = await store_upload(file)
    except UploadValidationError as exc:
        raise HTTPException(
            status_code=getattr(exc, "status_code", 422), detail=str(exc)
        ) from exc
    return {
        "file_id": stored["file_id"],
        "original_filename": stored["original_filename"],
        "size_bytes": stored["size_bytes"],
        "mime_type": stored["mime_type"],
        "source_format": stored["source_format"],
    }


@router.get("/files/{file_id}/download")
def download(file_id: str):
    row = db.get_file(file_id)
    if row is None:
        raise HTTPException(status_code=404, detail="file not found")
    path = row["output_storage_path"] or row["input_storage_path"]
    if not path or not Path(path).is_file():
        raise HTTPException(status_code=410, detail="file expired or already removed")
    filename = row["output_filename"] or Path(path).name
    return FileResponse(path, media_type=row["mime_type"] or "application/octet-stream",
                        filename=filename)


@router.delete("/files/{file_id}")
def delete_file(file_id: str):
    row = db.get_file(file_id)
    if row is None:
        raise HTTPException(status_code=404, detail="file not found")
    for key in ("input_storage_path", "output_storage_path"):
        p = row.get(key)
        if p:
            try:
                Path(p).unlink(missing_ok=True)
            except OSError:
                pass
    db.delete_file(file_id)
    return {"deleted": True, "file_id": file_id}
