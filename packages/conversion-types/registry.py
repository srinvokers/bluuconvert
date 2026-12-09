"""Format registry: every source -> target pair OpenConvert knows about.

``status`` is ``"supported"`` when this deployment can do it honestly,
or ``"docker-required"`` when it needs a service this deployment does
not run (currently unused: every pair is supported, since the api
Docker image bundles LibreOffice and Tesseract and a bare install is
expected to provide them too).
"""

FORMATS = [
    # Images (Pillow) — supported
    {"source": "jpg", "target": "png", "engine": "image", "status": "supported"},
    {"source": "jpg", "target": "webp", "engine": "image", "status": "supported"},
    {"source": "jpg", "target": "pdf", "engine": "image", "status": "supported"},
    {"source": "png", "target": "jpg", "engine": "image", "status": "supported"},
    {"source": "png", "target": "webp", "engine": "image", "status": "supported"},
    {"source": "png", "target": "pdf", "engine": "image", "status": "supported"},
    {"source": "webp", "target": "png", "engine": "image", "status": "supported"},
    {"source": "webp", "target": "jpg", "engine": "image", "status": "supported"},
    {"source": "webp", "target": "pdf", "engine": "image", "status": "supported"},
    {"source": "gif", "target": "png", "engine": "image", "status": "supported"},
    {"source": "bmp", "target": "png", "engine": "image", "status": "supported"},
    # PDF out (pypdf / pdfplumber / pypdfium2) — supported
    {"source": "pdf", "target": "txt", "engine": "pdf", "status": "supported"},
    {"source": "pdf", "target": "png", "engine": "pdf", "status": "supported"},
    {"source": "pdf", "target": "jpg", "engine": "pdf", "status": "supported"},
    {"source": "pdf", "target": "docx", "engine": "pdf", "status": "supported"},
    {"source": "pdf", "target": "xlsx", "engine": "pdf", "status": "supported"},
    {"source": "pdf", "target": "pptx", "engine": "pdf", "status": "supported"},
    {"source": "pdf", "target": "csv", "engine": "pdf", "status": "supported"},
    # Spreadsheets (openpyxl) — supported
    {"source": "csv", "target": "xlsx", "engine": "spreadsheet", "status": "supported"},
    {"source": "xlsx", "target": "csv", "engine": "spreadsheet", "status": "supported"},
    # Plain text out of Office docs — supported
    {"source": "docx", "target": "txt", "engine": "office", "status": "supported"},
    # Office -> PDF via headless LibreOffice. In Docker/production
    # the same pairs use the LibreOffice bundled in the api image.
    {"source": "docx", "target": "pdf", "engine": "office", "status": "supported"},
    {"source": "xlsx", "target": "pdf", "engine": "office", "status": "supported"},
    {"source": "pptx", "target": "pdf", "engine": "office", "status": "supported"},
    # OCR via Tesseract + pytesseract (langs eng+ind+osd); in
    # Docker/production the same pairs use the Tesseract bundled in
    # the api image.
    {"source": "jpg", "target": "txt", "engine": "ocr", "status": "supported"},
    {"source": "png", "target": "txt", "engine": "ocr", "status": "supported"},
    {"source": "pdf", "target": "txt-ocr", "engine": "ocr", "status": "supported"},
]

SUPPORTED = {(f["source"], f["target"]) for f in FORMATS if f["status"] == "supported"}
DOCKER_REQUIRED = {(f["source"], f["target"]) for f in FORMATS if f["status"] == "docker-required"}


def lookup(source: str, target: str) -> dict | None:
    for f in FORMATS:
        if f["source"] == source and f["target"] == target:
            return f
    return None
