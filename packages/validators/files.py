"""Upload validation: size, extension, magic bytes, MIME."""

from __future__ import annotations

import io
import os
import zipfile

from packages.shared.magic import (
    EXTENSION_FORMATS,
    MAX_UPLOAD_BYTES,
    MIME_TYPES,
    detect_format,
)


class UploadValidationError(ValueError):
    """Raised when an upload fails validation; message is safe to return."""

    status_code = 422


class UploadTooLargeError(UploadValidationError):
    """Upload exceeds the size limit; maps to HTTP 413 (see L2)."""

    status_code = 413


# Total input size cap for one multi-file request (batch conversion,
# PDF merge). Per-file uploads are already capped at MAX_UPLOAD_BYTES,
# but 10 files x 25 MB is 250 MB of input for one request — too much
# for one job on a small box. From MAX_TOTAL_INPUT_MB (default 100),
# clamped to 10..1000 MB. Reject with 413, like the per-file limit.
def _max_total_input_bytes() -> int:
    raw = os.environ.get("MAX_TOTAL_INPUT_MB")
    if raw is None or not str(raw).strip():
        return 100 * 1024 * 1024
    try:
        mb = float(str(raw).strip())
    except (TypeError, ValueError):
        return 100 * 1024 * 1024
    mb = max(10.0, min(1000.0, mb))
    return int(mb * 1024 * 1024)


MAX_TOTAL_INPUT_BYTES = _max_total_input_bytes()

# Office zip-bomb bounds (M7): OOXML files are ZIP containers, and a
# small compressed upload can expand to gigabytes when LibreOffice or
# openpyxl/python-docx reads it. The central directory is inspected
# before any parser touches the file: entry count, total uncompressed
# size and compression ratio are all bounded. A legit Office file is
# a few hundred entries at most and compresses maybe 5-10x; the caps
# below leave wide headroom while bounding extraction work.
MAX_OFFICE_ZIP_ENTRIES = 1000
MAX_OFFICE_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_OFFICE_COMPRESSION_RATIO = 100

OFFICE_FORMATS = ("docx", "xlsx", "pptx")


def validate_office_zip(data: bytes) -> None:
    """Reject a zip-bomb (or corrupt) Office container.

    Reads only the ZIP central directory — nothing is extracted.
    Raises UploadValidationError on a broken archive, too many
    entries, too much uncompressed data, or an implausible
    compression ratio.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
    except zipfile.BadZipFile as exc:
        raise UploadValidationError("not a valid Office file") from exc
    if len(infos) > MAX_OFFICE_ZIP_ENTRIES:
        raise UploadValidationError(
            f"Office file has too many entries ({len(infos)} > "
            f"{MAX_OFFICE_ZIP_ENTRIES})"
        )
    total = sum(info.file_size for info in infos)
    if total > MAX_OFFICE_UNCOMPRESSED_BYTES:
        raise UploadValidationError(
            "Office file expands to too much data "
            f"({total} bytes > {MAX_OFFICE_UNCOMPRESSED_BYTES})"
        )
    if total > MAX_OFFICE_COMPRESSION_RATIO * len(data):
        raise UploadValidationError(
            "Office file compression ratio is implausible "
            f"({total} bytes from {len(data)} bytes)"
        )


def validate_upload(filename: str, data: bytes, content_type: str | None = None) -> dict:
    """Validate one uploaded file.

    Returns ``{"source_format": ..., "mime_type": ..., "size_bytes": ...}``.
    Raises UploadValidationError on any failure. Checks, in order:
    non-empty, <= 25 MB, known extension, magic bytes match the extension
    family (a .pdf that is not ``%PDF`` is rejected).
    """
    if not filename or not data:
        raise UploadValidationError("empty file")
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadTooLargeError(
            f"file exceeds 25 MB limit ({len(data)} bytes)"
        )
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in EXTENSION_FORMATS:
        raise UploadValidationError(f"unsupported file extension '.{ext}'")
    fmt = detect_format(data, ext)
    if fmt is None:
        raise UploadValidationError("could not determine file type from content")
    if fmt == "zip":
        raise UploadValidationError("ZIP archive is not a supported Office file")
    expected = EXTENSION_FORMATS[ext]
    if fmt != expected:
        raise UploadValidationError(
            f"file content is {fmt}, not {expected} as the extension claims"
        )
    if fmt in OFFICE_FORMATS:
        # Zip-bomb / corrupt-container check before LibreOffice or any
        # parser reads the file (M7).
        validate_office_zip(data)
    return {
        "source_format": fmt,
        "mime_type": MIME_TYPES[fmt],
        "size_bytes": len(data),
    }
