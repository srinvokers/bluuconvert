"""OCR adapter — a stub, by necessity.

Tesseract is NOT installed in this VM (``which tesseract`` returns
nothing) and there is no OCR engine available. This adapter therefore
always reports unavailable and raises ConversionNotSupported (HTTP 501)
with a clear message. It never fabricates OCR text.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from conversion_types.types import ConversionNotSupported, ConversionOptions

OCR_MESSAGE = (
    "OCR requires Tesseract, which is not installed in this VM. "
    "Install tesseract-ocr (or run the OCR service via Docker) to enable it."
)


def is_available() -> bool:
    return shutil.which("tesseract") is not None


def can_handle(source: str, target: str) -> bool:
    return source in {"jpg", "png", "webp", "pdf"} and target in {"txt", "txt-ocr"}


def convert(input_path: str | Path, output_path: str | Path, options: ConversionOptions) -> dict:
    raise ConversionNotSupported(OCR_MESSAGE)
