"""Health / formats / capabilities endpoints."""

from __future__ import annotations

import shutil

import PIL
import openpyxl
import pypdf
from fastapi import APIRouter

from conversion_types import registry
from packages.shared.magic import MAX_UPLOAD_BYTES

from ..services import db

router = APIRouter()

VERSION = "0.1.0"


def _ocr_status() -> str:
    if not shutil.which("tesseract"):
        return "unavailable (tesseract not installed)"
    try:
        from conversion_router.adapters.ocr_adapter import tesseract_version

        version = tesseract_version()
    except Exception:
        version = None
    return f"available (tesseract {version})" if version else "available (tesseract)"


def engine_status() -> dict:
    try:
        import pypdfium2  # noqa: F401
        render = "available (pypdfium2)"
    except ImportError:
        render = "unavailable"
    return {
        "pdf": f"available (pypdf {pypdf.__version__})",
        "pdf_render": render,
        "pdf_tables": "available (pdfplumber)",
        "image": f"available (Pillow {PIL.__version__})",
        "spreadsheet": f"available (openpyxl {openpyxl.__version__})",
        "ocr": _ocr_status(),
        "office_pdf": (
            "available (LibreOffice)"
            if shutil.which("libreoffice") or shutil.which("soffice")
            else "unavailable (LibreOffice not installed; install LibreOffice or run the api Docker image)"
        ),
    }


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "version": VERSION, "engines": engine_status()}


@router.get("/formats")
def formats() -> dict:
    return {"formats": registry.FORMATS}


@router.get("/capabilities")
def capabilities() -> dict:
    return {
        "version": VERSION,
        "engines": engine_status(),
        # No queue: jobs run synchronously in-process (there is no
        # Redis worker and no in-memory queue — the old queue facade
        # was deleted). "limits" reports the configured values, not
        # hardcoded ones, so they stay true when MAX_FILE_MB or
        # RETENTION_HOURS are overridden.
        "queue": "none (jobs are processed synchronously in-process)",
        "storage": "local disk under storage/ (uploads/outputs), SQLite jobs.db",
        "limits": {
            "max_upload_bytes": MAX_UPLOAD_BYTES,
            "file_ttl_seconds": int(db.retention_hours() * 3600),
        },
        "supported_pairs": sorted(registry.SUPPORTED),
        "docker_required_pairs": sorted(registry.DOCKER_REQUIRED),
    }
