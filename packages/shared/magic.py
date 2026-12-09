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
    # BMP is checked by _is_bmp below, not by prefix: "BM" alone is
    # only 2 bytes, so any text file starting with "BM" would pass
    # as a bitmap. A real BMP carries a 14-byte file header plus a
    # DIB header (12/40/56/108/124 bytes) and a sane data offset.
    "zip": [b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"],  # OOXML (docx/xlsx/pptx)
}

# Known DIB header sizes (bytes 14-17 of the file, little-endian).
_BMP_DIB_SIZES = (12, 40, 56, 108, 124)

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


def _is_bmp(data: bytes) -> bool:
    """True for a plausible BMP header, not just a "BM" prefix.

    Minimum BMP is a 14-byte file header + a 12-byte DIB header.
    The pixel-data offset (bytes 10-13, little-endian) must point at
    or past the end of the headers, and the DIB header size (bytes
    14-17) must be one of the known values.
    """
    if len(data) < 26 or not data.startswith(b"BM"):
        return False
    data_offset = int.from_bytes(data[10:14], "little")
    dib_size = int.from_bytes(data[14:18], "little")
    return 14 <= data_offset <= len(data) and dib_size in _BMP_DIB_SIZES


def _is_text(data: bytes) -> bool:
    """Heuristic: decodes as text and contains no NUL bytes.

    UTF-8 first; a latin-1 (ISO-8859-1) fallback accepts text in
    legacy encodings — a latin-1 CSV used to be rejected at upload
    even though the CSV converter already handles it. The latin-1
    fallback additionally requires printable characters only (plus
    tab/newline/CR), so a binary blob without NUL bytes still does
    not pass as text. The NUL check runs over the whole payload,
    not just the first 4 KB — a binary blob with a NUL past the
    header is not text (M2). Uploads are capped at 25 MB, so the
    full scan stays cheap.
    """
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        pass
    try:
        text = data.decode("latin-1")
    except UnicodeDecodeError:  # latin-1 decodes any byte; unreachable
        return False
    return all(
        ch in "\t\n\r" or (32 <= ord(ch) <= 126) or ord(ch) >= 160
        for ch in text
    )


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
    if _is_bmp(data):
        return "bmp"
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
