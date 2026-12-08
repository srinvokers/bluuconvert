"""Image operation endpoints: convert, resize, compress."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, UploadFile

from conversion_router.adapters import image_adapter
from conversion_types.types import ConversionError, ConversionOptions
from packages.shared.magic import MIME_TYPES
from packages.shared.storage import new_file_id, outputs_dir
from packages.validators.files import UploadValidationError

from ..services import db
from ..services.rate_limit import run_in_conversion_slot
from ..services.uploads import output_download_url, record_output, store_upload

router = APIRouter()

IMAGE_SOURCES = {"jpg", "png", "webp", "gif", "bmp"}
IMAGE_TARGETS = {"jpg", "png", "webp"}


def _validate_dims(width: int | None, height: int | None) -> None:
    """Reject non-positive / over-limit resize dims early (C1).

    The adapter re-validates the computed target size; this check
    fails fast before the upload is stored.
    """
    for name, value in (("width", width), ("height", height)):
        if value is None:
            continue
        if value <= 0:
            raise HTTPException(
                status_code=422, detail=f"{name} must be positive, got {value}"
            )
        if value > image_adapter.MAX_RESIZE_SIDE_PX:
            raise HTTPException(
                status_code=422,
                detail=f"{name} exceeds the {image_adapter.MAX_RESIZE_SIDE_PX} px limit",
            )


async def _one_image(file: UploadFile) -> dict:
    try:
        stored = await store_upload(file)
    except UploadValidationError as exc:
        raise HTTPException(
            status_code=getattr(exc, "status_code", 422), detail=str(exc)
        ) from exc
    if stored["source_format"] not in IMAGE_SOURCES:
        raise HTTPException(
            status_code=422,
            detail=f"expected an image file, got {stored['source_format']}",
        )
    return stored


def _finish(stored, out_path: Path, output_filename: str, result: dict) -> dict:
    out_id = out_path.stem
    mime = MIME_TYPES.get(out_path.suffix.lstrip(".").lower(), "application/octet-stream")
    record_output(out_id, None, out_path, output_filename, mime)
    return {
        "file_id": out_id,
        "output_filename": output_filename,
        "download_url": output_download_url(out_id),
        "mime_type": mime,
        "size_bytes": out_path.stat().st_size,
        "warning": result.get("warning"),
        "extra": result.get("extra", {}),
    }


@router.post("/images/convert")
async def convert_image(
    file: UploadFile,
    target_format: str = Form(...),
    quality: int | None = Form(None),
    width: int | None = Form(None),
    height: int | None = Form(None),
):
    stored = await _one_image(file)
    target_format = target_format.lower().strip()
    if target_format == "jpeg":
        target_format = "jpg"
    if target_format not in IMAGE_TARGETS and target_format != "pdf":
        raise HTTPException(
            status_code=422, detail=f"unsupported image target: {target_format}")
    _validate_dims(width, height)
    out_path = outputs_dir() / f"{new_file_id()}.{target_format}"
    try:
        # Sync Pillow work runs in a threadpool holding a conversion
        # slot, so it never blocks the event loop (C1/H2).
        result = await run_in_conversion_slot(
            image_adapter.convert,
            stored["storage_path"], out_path,
            ConversionOptions(quality=quality, width=width, height=height),
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    stem = Path(stored["original_filename"]).stem or "image"
    return _finish(stored, out_path, f"{stem}.{target_format}", result)


@router.post("/images/resize")
async def resize_image(
    file: UploadFile,
    width: int | None = Form(None),
    height: int | None = Form(None),
):
    if not width and not height:
        raise HTTPException(status_code=422, detail="provide width and/or height")
    _validate_dims(width, height)
    stored = await _one_image(file)
    fmt = stored["source_format"]
    out_path = outputs_dir() / f"{new_file_id()}.{fmt}"
    try:
        result = await run_in_conversion_slot(
            image_adapter.resize, stored["storage_path"], out_path, width, height
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    stem = Path(stored["original_filename"]).stem or "image"
    return _finish(stored, out_path, f"{stem}-resized.{fmt}", result)


@router.post("/images/compress")
async def compress_image(file: UploadFile, quality: int = Form(70)):
    stored = await _one_image(file)
    fmt = stored["source_format"]
    out_path = outputs_dir() / f"{new_file_id()}.{fmt}"
    try:
        result = await run_in_conversion_slot(
            image_adapter.compress, stored["storage_path"], out_path, quality
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    stem = Path(stored["original_filename"]).stem or "image"
    return _finish(stored, out_path, f"{stem}-compressed.{fmt}", result)
