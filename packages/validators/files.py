"""Upload validation: size, extension, magic bytes, MIME."""

from __future__ import annotations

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
    return {
        "source_format": fmt,
        "mime_type": MIME_TYPES[fmt],
        "size_bytes": len(data),
    }
