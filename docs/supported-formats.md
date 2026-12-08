# OpenConvert — Supported Formats

Status legend:

- **Verified** — exercised by a test in `tests/` that ran and passed in
  this VM on 2026-12-08 (full suite: **67 passed, 0 failed**,
  `.venv/bin/python -m pytest tests/ -q`).
- **Supported — not test-verified** — present in the backend's format
  registry (`packages/conversion-types/registry.py`, 27 pairs total)
  but not covered by a test in this run.
- **Docker-required** — implemented via Gotenberg/LibreOffice; returns
  `501` in this VM. The 501 itself is test-verified.
- **Not implemented** — the router rejects the pair with `422`.

## Images (Pillow)

| From | To | Engine | Status |
| --- | --- | --- | --- |
| JPG | PNG | Pillow | Verified |
| JPG | WEBP | Pillow | Verified |
| JPG | PDF | Pillow | Verified |
| PNG | JPG | Pillow | Verified |
| PNG | WEBP | Pillow | Supported — not test-verified |
| PNG | PDF | Pillow | Supported — not test-verified |
| WEBP | PNG | Pillow | Verified |
| WEBP | JPG | Pillow | Supported — not test-verified |
| WEBP | PDF | Pillow | Supported — not test-verified |
| GIF | PNG | Pillow | Supported — not test-verified |
| BMP | PNG | Pillow | Supported — not test-verified |

Image tools (`POST /api/v1/images/{convert,resize,compress}`) — all Verified.

## PDF (pypdf / pdfplumber)

| From | To | Engine | Status |
| --- | --- | --- | --- |
| PDF | TXT | pdfplumber | Verified |
| PDF | PNG | pypdfium2 | Supported — not test-verified |
| PDF | JPG | pypdfium2 | Supported — not test-verified |
| PDF | DOCX | pdf engine | Supported — not test-verified |
| PDF | XLSX | pdf engine | Supported — not test-verified |
| PDF | PPTX | pdf engine | Supported — not test-verified |
| PDF | CSV | pdf engine | Supported — not test-verified |

PDF tools — all Verified: merge, split, compress, rotate
(`POST /api/v1/pdf/{merge,split,compress,rotate}`), plus
`POST /api/v1/pdf/extract-text`.

| From | To | Engine | Status |
| --- | --- | --- | --- |
| PDF (or image) | searchable PDF (OCR) | Tesseract | Docker-required (501 verified; Tesseract not installed in this VM) |

## Spreadsheets (openpyxl)

| From | To | Engine | Status |
| --- | --- | --- | --- |
| CSV | XLSX | openpyxl | Verified |
| XLSX | CSV | openpyxl | Verified |

## Office documents (LibreOffice)

| From | To | Engine | Status |
| --- | --- | --- | --- |
| DOCX | TXT | office adapter | Supported — not test-verified |
| DOCX | PDF | LibreOffice (headless) | Verified |
| XLSX | PDF | LibreOffice (headless) | Verified |
| PPTX | PDF | LibreOffice (headless) | Verified |

Note: Office → PDF was enabled by the user on 2026-12-08. It runs
headless LibreOffice 24.2.7.2 (`/usr/bin/libreoffice`) as a subprocess
with no shell, a per-job profile dir, a 120s timeout, and PDF output
validation. In Docker/production the same pairs go through Gotenberg
instead (see `docker-compose.yml`).

## OCR (image → text)

| From | To | Engine | Status |
| --- | --- | --- | --- |
| JPG / PNG | TXT | Tesseract | Docker-required (501) |
| PDF | TXT (OCR) | Tesseract | Docker-required (501) |

## Rejected

Any other pair (e.g. JPG → MP4, MP3 → WAV) returns `422`. Corrupt,
empty, and oversized (> `MAX_FILE_MB`, default 25 MB) uploads are
rejected with `422` — covered by
`tests/integration/test_api_conversions.py`.
