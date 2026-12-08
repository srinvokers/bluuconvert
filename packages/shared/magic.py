"""Magic-byte file-type detection.

Detects the *actual* type of an uploaded file from its first bytes, so a
renamed executable cannot pass as a PDF/image. Never trust the extension
or the client-supplied MIME type alone.
"""

import os

# format -> (magic prefix, offset check)
_SIGNATURES = {
    "pdf": [b"%PDF"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "gif": [b"GIF87a", b"GIF89a"],
    "bmp": [b"BM"],
    "zip": [b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"],  # OOXML (docx/xlsx/pptx)
}

# Extension -> canonical source format (used only after magic check passes).
EXTENSION_FORMATS = {
    "pdf": "pdf",
    "png": "png",
    "jpg": "jpg",
    "jpeg": "jpg",
    "webp": "webp",
    "gif": "gif",
    "bmp": "bmp",
    "docx": "docx",
    "xlsx": "xlsx",
    "pptx": "pptx",
    "csv": "csv",
    "txt": "txt",
}

MIME_TYPES = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "csv": "text/csv",
    "txt": "text/plain",
}

# Max upload size, from MAX_FILE_MB (default 25 MB, clamped to 1..100).
# Read once at import; invalid, empty or missing values fall back to 25.
def _max_upload_bytes() -> int:
    raw = os.environ.get("MAX_FILE_MB")
    if raw is None or not str(raw).strip():
        return 25 * 1024 * 1024
    try:
        mb = float(str(raw).strip())
    except (TypeError, ValueError):
        return 25 * 1024 * 1024
    mb = max(1.0, min(100.0, mb))
    return int(mb * 1024 * 1024)


MAX_UPLOAD_BYTES = _max_upload_bytes()


def _is_webp(data: bytes) -> bool:
    return len(data) >= 12 and data[0:4] == b"RIFF" and data[8:12] == b"WEBP"


def _is_text(data: bytes) -> bool:
    """Heuristic: decodes as UTF-8 and contains no NUL bytes.

    The NUL check runs over the whole payload, not just the first
    4 KB — a binary blob with a NUL past the header is not text
    (M2). Uploads are capped at 25 MB, so the full scan stays cheap.
    """
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def detect_format(data: bytes, filename_ext: str | None = None) -> str | None:
    """Return the canonical format detected from magic bytes, or None.

    For ZIP-based Office files and plain text the extension disambiguates
    (docx vs xlsx vs pptx; csv vs txt), but only after the magic check
    has already confirmed the family.
    """
    if not data:
        return None
    for fmt, magics in _SIGNATURES.items():
        if any(data.startswith(m) for m in magics):
            if fmt == "zip":
                # OOXML: extension decides which Office type it is.
                return filename_ext if filename_ext in ("docx", "xlsx", "pptx") else "zip"
            return fmt
    if _is_webp(data):
        return "webp"
    if _is_text(data):
        if filename_ext in ("csv", "txt"):
            return filename_ext
        return "txt"
    return None


def sniff_mime(data: bytes, filename_ext: str | None = None) -> str:
    fmt = detect_format(data, filename_ext)
    return MIME_TYPES.get(fmt or "", "application/octet-stream")
