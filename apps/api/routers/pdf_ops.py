"""PDF operation endpoints: merge, split, compress, rotate, ocr, extract-text,
watermark, page-numbers, extract-pages, delete-pages, extract-images."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, UploadFile

from conversion_router.adapters import ocr_adapter, pdf_adapter
from conversion_types.types import ConversionError, ConversionNotSupported
from packages.shared.storage import new_file_id, outputs_dir
from packages.validators.files import MAX_TOTAL_INPUT_BYTES, UploadValidationError

from ..services import db
from ..services.rate_limit import run_in_conversion_slot
from ..services.uploads import (
    output_download_url,
    record_output,
    store_upload,
    upload_spool_size,
)

router = APIRouter()

# At most 10 files per merge, same cap as batch conversions: an
# unbounded merge is an unbounded amount of work and memory (each
# file is up to 25 MB and all are loaded via pypdf).
MAX_MERGE_FILES = 10

# Extract-text answers inline as JSON, not as a file download, so
# the returned text is capped: a 1000-page PDF can yield megabytes
# of text. Over the cap the response is truncated and flagged.
MAX_EXTRACT_CHARS = 1_000_000


def _require_pdf(stored: dict) -> None:
    if stored["source_format"] != "pdf":
        raise HTTPException(
            status_code=422,
            detail=f"expected a PDF file, got {stored['source_format']}",
        )


def _finish(job_id, stored, out_path: Path, output_filename: str, mime: str, extra: dict) -> dict:
    out_id = out_path.stem
    record_output(out_id, job_id, out_path, output_filename, mime)
    return {
        "file_id": out_id,
        "output_filename": output_filename,
        "download_url": output_download_url(out_id),
        "mime_type": mime,
        "size_bytes": out_path.stat().st_size,
        "warning": extra.get("warning"),
        "extra": extra.get("extra", {}),
    }


async def _one_pdf(file: UploadFile) -> dict:
    try:
        stored = await store_upload(file)
    except UploadValidationError as exc:
        raise HTTPException(
            status_code=getattr(exc, "status_code", 422), detail=str(exc)
        ) from exc
    _require_pdf(stored)
    return stored


def _out_path(ext: str) -> Path:
    return outputs_dir() / f"{new_file_id()}.{ext}"


@router.post("/pdf/merge")
async def merge(files: list[UploadFile]):
    if len(files) < 2:
        raise HTTPException(status_code=422, detail="merge needs at least 2 PDF files")
    if len(files) > MAX_MERGE_FILES:
        raise HTTPException(
            status_code=422,
            detail=f"merge is limited to {MAX_MERGE_FILES} files, got {len(files)}",
        )
    # Total-size quota (M4), same cap as batch: pre-check from the
    # spool sizes before anything is stored (0 means "unknown", so
    # the pre-check is skipped then and the stored sizes decide).
    spool_sizes = [upload_spool_size(f) for f in files]
    if spool_sizes and all(s > 0 for s in spool_sizes) and sum(spool_sizes) > MAX_TOTAL_INPUT_BYTES:
        raise HTTPException(
            status_code=413,
            detail=(
                f"merge total input size {sum(spool_sizes)} bytes exceeds the "
                f"{MAX_TOTAL_INPUT_BYTES} bytes limit"
            ),
        )
    stored_list = []
    for f in files:
        stored_list.append(await _one_pdf(f))
    total_stored = sum(s["size_bytes"] for s in stored_list)
    if total_stored > MAX_TOTAL_INPUT_BYTES:
        raise HTTPException(
            status_code=413,
            detail=(
                f"merge total input size {total_stored} bytes exceeds the "
                f"{MAX_TOTAL_INPUT_BYTES} bytes limit"
            ),
        )
    out_path = _out_path("pdf")
    try:
        result = await run_in_conversion_slot(
            pdf_adapter.merge_pdfs, [s["storage_path"] for s in stored_list], out_path
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored_list[0], out_path, "merged.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/split")
async def split(file: UploadFile, pages: str = Form("all")):
    stored = await _one_pdf(file)
    ext = "zip" if pages.strip().lower() == "all" else "pdf"
    out_path = _out_path(ext)
    try:
        result = await run_in_conversion_slot(
            pdf_adapter.split_pdf, stored["storage_path"], out_path, pages
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    mime = "application/zip" if ext == "zip" else "application/pdf"
    return _finish(None, stored, out_path, f"split.{ext}", mime,
                   {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/compress")
async def compress(file: UploadFile):
    stored = await _one_pdf(file)
    out_path = _out_path("pdf")
    try:
        result = await run_in_conversion_slot(
            pdf_adapter.compress_pdf, stored["storage_path"], out_path
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "compressed.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/rotate")
async def rotate(file: UploadFile, angle: int = Form(90), pages: str | None = Form(None)):
    stored = await _one_pdf(file)
    out_path = _out_path("pdf")
    try:
        result = await run_in_conversion_slot(
            pdf_adapter.rotate_pdf, stored["storage_path"], out_path, angle, pages
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "rotated.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/ocr")
async def ocr(file: UploadFile):
    stored = await _one_pdf(file)
    out_path = _out_path("pdf")
    try:
        # OCR is synchronous CPU-bound work; run it in a threadpool
        # holding a conversion slot so the event loop stays responsive.
        result = await run_in_conversion_slot(
            ocr_adapter.ocr_pdf_to_searchable_pdf, stored["storage_path"], out_path
        )
    except ConversionNotSupported as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "ocr.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/extract-text")
async def extract_text(file: UploadFile):
    stored = await _one_pdf(file)
    try:
        text = await run_in_conversion_slot(
            pdf_adapter.extract_text, stored["storage_path"]
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # Inline JSON answer: cap the text so one huge PDF cannot
    # produce a multi-MB response. The full text is still available
    # via PDF -> TXT conversion (a file download).
    truncated = len(text) > MAX_EXTRACT_CHARS
    if truncated:
        text = text[:MAX_EXTRACT_CHARS]
    return {
        "text": text,
        "chars": len(text),
        "truncated": truncated,
        "source_filename": stored["original_filename"],
    }


@router.post("/pdf/watermark")
async def watermark(
    file: UploadFile,
    text: str = Form(...),
    opacity: float = Form(0.3),
    position: str = Form("diagonal"),
):
    stored = await _one_pdf(file)
    out_path = _out_path("pdf")
    try:
        result = await run_in_conversion_slot(
            pdf_adapter.watermark_pdf,
            stored["storage_path"], out_path, text, opacity, position,
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "watermarked.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/page-numbers")
async def page_numbers(file: UploadFile, format: str = Form("Page N of M")):
    stored = await _one_pdf(file)
    out_path = _out_path("pdf")
    try:
        result = await run_in_conversion_slot(
            pdf_adapter.stamp_page_numbers, stored["storage_path"], out_path, format
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "numbered.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/extract-pages")
async def extract_pages(file: UploadFile, pages: str = Form(...)):
    stored = await _one_pdf(file)
    out_path = _out_path("pdf")
    try:
        result = await run_in_conversion_slot(
            pdf_adapter.extract_pages_pdf, stored["storage_path"], out_path, pages
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "extracted.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/delete-pages")
async def delete_pages(file: UploadFile, pages: str = Form(...)):
    stored = await _one_pdf(file)
    out_path = _out_path("pdf")
    try:
        result = await run_in_conversion_slot(
            pdf_adapter.delete_pages, stored["storage_path"], out_path, pages
        )
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "deleted.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/extract-images")
async def extract_images(file: UploadFile):
    stored = await _one_pdf(file)
    out_path = _out_path("zip")
    try:
        result = await run_in_conversion_slot(
            pdf_adapter.extract_images, stored["storage_path"], out_path
        )
    except ConversionError as exc:
        if str(exc) == pdf_adapter.NO_IMAGES_MESSAGE:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "images.zip",
                   "application/zip", {"warning": result["warning"], "extra": result["extra"]})
