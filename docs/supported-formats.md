# OpenConvert — Supported Formats

Status legend:

- **Verified** — exercised by a test in `tests/` that ran and passed in
  this VM on 2026-12-09 (full suite: **172 passed, 0 failed**,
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
`POST /api/v1/pdf/extract-text`, watermark, page numbers, extract
pages, delete pages, extract images
(`POST /api/v1/pdf/{watermark,page-numbers,extract-pages,delete-pages,extract-images}`).

| From | To | Engine | Status |
| --- | --- | --- | --- |
| PDF | searchable PDF (OCR) | Tesseract 5.3.4 | Verified |

### PDF reconstruction quality (PDF → DOCX / XLSX / PPTX / CSV)

Best-effort reconstruction from extracted text/tables — every such
output carries a quality warning in the response. Verified against
`tests/fixtures/sample.pdf`, `multipage.pdf`, `with_image.pdf` and
`with_table.pdf` (see `tests/integration/test_reconstruction_api.py`):

- **DOCX:** page text survives as paragraphs under a "Page N"
  heading; ruled tables detected by pdfplumber become real Word
  tables, with surrounding text kept in reading order around them.
  Layout, fonts and embedded images are NOT preserved.
- **XLSX:** detected tables become a "Tables" sheet (one labelled
  block per table, "Page N — Table M"). If no table is detected the
  file falls back to a sheet labelled "Text" with Page/Text rows —
  one text line per row.
- **PPTX:** one slide per page; the slide title is the page's first
  non-empty line and the remaining lines follow as body text.
  Layout, fonts and embedded images are NOT preserved.
- **CSV:** detected tables are written as CSV rows; with no table,
  one text line per row under a "text" header.
- **What does not survive in any target:** original layout and
  positions, fonts and sizes, and embedded images (e.g.
  `with_image.pdf` keeps only its caption text — use
  `POST /api/v1/pdf/extract-images` to get the images themselves).
  Scanned/image-only PDFs have no extractable text at all — OCR
  them first (`txt-ocr` / `POST /api/v1/pdf/ocr`).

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
| JPG / PNG | TXT | Tesseract 5.3.4 (langs `ind+eng`) | Verified |
| PDF | TXT (OCR) | Tesseract 5.3.4 | Verified |

Note: Tesseract 5.3.4 was installed via apt on 2026-12-08
(`tesseract-ocr tesseract-ocr-eng tesseract-ocr-ind`). Apt installs
do **not** persist across VM restarts (only `~` persists) — after a
restart, reinstall with the same command (see `docs/deployment.md`)
or OCR returns 501 again. In Docker/production, Tesseract runs in
the OCR service container instead.

## Rejected

Any other pair (e.g. JPG → MP4, MP3 → WAV) returns `422`. Corrupt,
empty, and oversized (> `MAX_FILE_MB`, default 25 MB) uploads are
rejected with `422` — covered by
`tests/integration/test_api_conversions.py`.
