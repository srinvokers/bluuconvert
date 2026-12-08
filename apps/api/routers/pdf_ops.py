"""PDF operation endpoints: merge, split, compress, rotate, ocr, extract-text."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, UploadFile

from conversion_router.adapters import ocr_adapter, pdf_adapter
from conversion_types.types import ConversionError
from packages.shared.storage import new_file_id, outputs_dir
from packages.validators.files import UploadValidationError

from ..services import db
from ..services.uploads import output_download_url, record_output, store_upload

router = APIRouter()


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
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _require_pdf(stored)
    return stored


def _out_path(ext: str) -> Path:
    return outputs_dir() / f"{new_file_id()}.{ext}"


@router.post("/pdf/merge")
async def merge(files: list[UploadFile]):
    if len(files) < 2:
        raise HTTPException(status_code=422, detail="merge needs at least 2 PDF files")
    stored_list = []
    for f in files:
        stored_list.append(await _one_pdf(f))
    out_path = _out_path("pdf")
    try:
        result = pdf_adapter.merge_pdfs([s["storage_path"] for s in stored_list], out_path)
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
        result = pdf_adapter.split_pdf(stored["storage_path"], out_path, pages)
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
        result = pdf_adapter.compress_pdf(stored["storage_path"], out_path)
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "compressed.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/rotate")
async def rotate(file: UploadFile, angle: int = Form(90), pages: str | None = Form(None)):
    stored = await _one_pdf(file)
    out_path = _out_path("pdf")
    try:
        result = pdf_adapter.rotate_pdf(stored["storage_path"], out_path, angle, pages)
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _finish(None, stored, out_path, "rotated.pdf",
                   "application/pdf", {"warning": result["warning"], "extra": result["extra"]})


@router.post("/pdf/ocr")
async def ocr(file: UploadFile):
    # Tesseract is not installed in this VM: never fake OCR output.
    stored = await _one_pdf(file)
    raise HTTPException(status_code=501, detail=ocr_adapter.OCR_MESSAGE)


@router.post("/pdf/extract-text")
async def extract_text(file: UploadFile):
    stored = await _one_pdf(file)
    try:
        text = pdf_adapter.extract_text(stored["storage_path"])
    except ConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"text": text, "chars": len(text), "source_filename": stored["original_filename"]}
