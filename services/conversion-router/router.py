"""Conversion router: detect type by magic bytes, validate, route to adapters.

Flow: ``route(source_format, target_format, input_path, ...)`` checks the
format registry first (unknown pair -> error; docker-required pair ->
501), then finds the first adapter whose ``can_handle`` matches and runs
it. Output files are written under the outputs dir with a randomised
internal name; the display filename keeps the original stem.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from conversion_types import registry
from conversion_types.types import (
    ConversionError,
    ConversionNotSupported,
    ConversionOptions,
    ConversionResult,
)
from packages.shared.magic import MIME_TYPES, detect_format

from .adapters import ADAPTERS


def detect_source_format(input_path: str | Path, filename_ext: str | None = None) -> str:
    data = Path(input_path).read_bytes()[:8192]
    fmt = detect_format(data, filename_ext)
    if fmt is None:
        raise ConversionError("could not determine file type from content")
    return fmt


def route(
    source_format: str,
    target_format: str,
    input_path: str | Path,
    output_dir: str | Path,
    original_filename: str = "file",
    options: ConversionOptions | None = None,
) -> ConversionResult:
    options = options or ConversionOptions()
    source_format = source_format.lower()
    target_format = target_format.lower()
    if target_format == "jpeg":
        target_format = "jpg"
    entry = registry.lookup(source_format, target_format)
    if entry is None:
        raise ConversionError(f"unsupported conversion: {source_format} -> {target_format}")
    if entry["status"] == "docker-required":
        if entry["engine"] == "ocr":
            raise ConversionNotSupported(
                "OCR requires Tesseract, which is not installed in this deployment. "
                "Install tesseract-ocr (or run the api Docker image, which bundles it) to enable it."
            )
        raise ConversionNotSupported(
            f"{source_format} -> {target_format} is not available in this "
            "deployment. Run the corresponding service via Docker to enable it."
        )
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    file_id = uuid.uuid4().hex
    # Provisional name; adapters that produce a ZIP (multi-page renders /
    # split-all) signal it via extra["archive"] and we rename afterwards.
    out_path = output_dir / f"{file_id}.{target_format}"
    ran = False
    result_dict: dict = {}
    for adapter in ADAPTERS:
        if adapter.can_handle(source_format, target_format):
            result_dict = adapter.convert(input_path, out_path, options)
            ran = True
            break
    if not ran:
        raise ConversionError(f"no adapter for {source_format} -> {target_format}")
    if target_format == "txt-ocr":
        # "txt-ocr" is an internal target name (OCR'd text); the file a
        # user downloads is plain text, so rename it to .txt instead of
        # serving the odd ".txt-ocr" extension (and text/plain below).
        txt_path = out_path.with_suffix(".txt")
        out_path.replace(txt_path)
        out_path = txt_path
        target_format = "txt"
    if result_dict.get("extra", {}).get("archive"):
        zip_path = output_dir / f"{file_id}.zip"
        out_path.replace(zip_path)
        out_path = zip_path
        target_format = "zip"
    stem = Path(original_filename).stem or "file"
    output_filename = f"{stem}.{target_format}"
    mime = MIME_TYPES.get(target_format, "application/octet-stream")
    if target_format == "zip":
        mime = "application/zip"
    return ConversionResult(
        output_path=str(out_path),
        output_filename=output_filename,
        mime_type=mime,
        engine=entry["engine"],
        warning=result_dict.get("warning"),
        extra=result_dict.get("extra", {}),
    )
