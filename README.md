# OpenConvert

Free, self-hosted, all-in-one document conversion. Upload a file, pick a
target format, download the result. No accounts, no watermarks, no paid APIs.

[![CI](https://github.com/srinvokers/openconvert/actions/workflows/ci.yml/badge.svg)](https://github.com/srinvokers/openconvert/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Contributors](https://img.shields.io/github/contributors/srinvokers/openconvert)](https://github.com/srinvokers/openconvert/graphs/contributors)
[![Stars](https://img.shields.io/github/stars/srinvokers/openconvert)](https://github.com/srinvokers/openconvert/stargazers)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

## Screenshots

![OpenConvert homepage: drag-and-drop upload, popular conversions, format categories](docs/screenshots/home.png)

<details>
<summary>Full homepage</summary>

![OpenConvert full homepage](docs/screenshots/home-full.png)

</details>

## Features

- **Images** — convert, resize, and compress JPG, PNG, WEBP, GIF, BMP, TIFF (Pillow, with decompression-bomb limits).
- **PDF tools** — merge, split, compress, rotate, extract text, images, and pages, watermark, page numbers, and OCR to searchable PDF.
- **Office to PDF** — DOCX, XLSX, PPTX via headless LibreOffice, with macro security locked down and output validated as a real PDF.
- **OCR** — image to text and scanned PDF to searchable PDF via Tesseract (English and Indonesian).
- **Spreadsheets** — CSV and XLSX conversion, including real tables in PDF to DOCX reconstruction where detectable.
- **Batch** — convert up to 10 files at once and download one ZIP.
- **Jobs** — job list with status, retry for failed jobs, and 1-hour retention with automatic cleanup.
- **Safety built in** — magic-byte validation, 25 MB per-file limit, 100 MB batch total, rate limiting (10 uploads/min/IP), and security headers. See `docs/security.md`.
- **Two frontends** — a Next.js 15 app (drag-and-drop, dark mode, Indonesian/English) and a plain HTML/JS fallback served by the API at `/`, so the service works with no build step.

## Tech stack

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165.2-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-15.5.28-black?logo=nextdotjs&logoColor=white)
![React](https://img.shields.io/badge/React-19.3.1-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-3.4.16-06B6D4?logo=tailwindcss&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![pytest](https://img.shields.io/badge/pytest-9.2.0-0A9EDC?logo=pytest&logoColor=white)
![Tesseract OCR](https://img.shields.io/badge/Tesseract_OCR-5.x-lightgrey)
![LibreOffice](https://img.shields.io/badge/LibreOffice-bundled-lightgrey)
![Pillow](https://img.shields.io/badge/Pillow-13.0.0-lightgrey)
![pypdf](https://img.shields.io/badge/pypdf-7.3.1-lightgrey)
![openpyxl](https://img.shields.io/badge/openpyxl-3.1.5-lightgrey)

| Layer | Technology |
| --- | --- |
| API | FastAPI + Uvicorn + Pydantic (Python 3.12) |
| Web | Next.js 15 + React 19 + TypeScript + Tailwind CSS |
| Conversions | Pillow, pypdf, pdfplumber, openpyxl, python-docx, python-pptx, Tesseract OCR, LibreOffice |
| Storage | SQLite (job records) + local disk (uploads/outputs), one named Docker volume |
| Shipping | Docker + Docker Compose (api + web only) |

## Quick start

### Docker (recommended)

```bash
cp .env.example .env   # optional; defaults work out of the box
docker compose up --build -d
# API: http://localhost:8000, Web: http://localhost:3000
```

Verified 2026-12-09: both images build, the api container becomes
healthy, the web serves 200, and PNG to JPG + DOCX to PDF conversions
complete through the containerized API. See `docs/deployment.md` for
backups and monitoring.

### Local development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r apps/api/requirements.txt
uvicorn apps.api.main:app --reload --port 8000
# API + static frontend: http://localhost:8000
# Interactive API docs:  http://localhost:8000/docs
```

```bash
cd apps/web
npm install
npm run dev        # http://localhost:3000
```

OCR needs Tesseract installed (`tesseract-ocr`, `tesseract-ocr-eng`,
`tesseract-ocr-ind`); Office to PDF needs LibreOffice. In Docker both
are bundled in the api image.

Try it:

```bash
curl -F "file=@tests/fixtures/sample.jpg" -F "target_format=png" \
  http://localhost:8000/api/v1/conversions
```

## Tests

```bash
python tests/fixtures/generate_fixtures.py
pytest -v
# Latest run (2026-12-09, api container): 198 passed
```

```bash
cd apps/web
npx tsc --noEmit
npm run build
```

Fixtures are real files generated by `tests/fixtures/generate_fixtures.py`
(Pillow, reportlab, openpyxl).

## Current limits

- 25 MB per file; 100 MB total per batch; max 10 files per batch.
- Max 4 concurrent conversions (at most 2 heavy-engine jobs at a time
  is recommended — see `docs/deployment.md` for the load-test numbers).
- Files and job records are kept for 1 hour (`RETENTION_HOURS`), then
  deleted automatically.
- Single-host deployment: SQLite + local disk. Scale past one host
  with shared/object storage first.
- PDF to DOCX/XLSX/PPTX reconstruction is best-effort; see
  `docs/supported-formats.md` for the verified format matrix.

## Project structure

```
apps/api/        FastAPI app (routers, services, jobs)
apps/web/        Next.js 15 frontend (src/app, src/components, src/lib)
services/        conversion router + adapters
packages/        shared types, validators, storage, magic-byte checks
workers/         cleanup worker (jobs run synchronously in-request)
tests/           unit + integration tests with real fixtures
docs/            architecture, API, security, formats, deployment
```

## Docs

- `docs/architecture.md` — components, router/adapters, storage, queue notes
- `docs/api.md` — every endpoint with request/response examples
- `docs/security.md` — threat model, controls, and the Phase 5 audit findings
- `docs/supported-formats.md` — format-pair matrix with verification status
- `docs/deployment.md` — Docker production, backups, monitoring, load test

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md)
first — it covers setup, tests, and the pull-request workflow.

## Contributors

Thanks to everyone who has contributed to OpenConvert.

<table>
  <tr>
    <td align="center">
      <a href="https://github.com/srinvokers">
        <img src="https://github.com/srinvokers.png" width="80" alt="srinvokers" /><br />
        <b>srinvokers</b>
      </a><br />Creator and maintainer
    </td>
    <td align="center">
      <a href="https://github.com/minaverse">
        <img src="https://github.com/minaverse.png" width="80" alt="minaverse" /><br />
        <b>minaverse</b>
      </a><br />Code review (PR #1)
    </td>
  </tr>
</table>

See the full list on the [contributors page](https://github.com/srinvokers/openconvert/graphs/contributors).

## Dependency licenses

Versions are the ones pinned in `apps/api/requirements.txt` and
`apps/web/package.json`; licenses were read from the installed package
metadata where available.

| Dependency | Version | License | Purpose |
| --- | --- | --- | --- |
| FastAPI | 0.165.2 | MIT | API framework |
| uvicorn | 0.56.0 | BSD-3-Clause | ASGI server |
| Starlette | 1.10.0 | BSD-3-Clause | FastAPI's web toolkit |
| Pydantic | 2.14.4 | MIT | Request/response validation |
| pypdf | 7.3.1 | BSD-3-Clause | PDF merge/split/rotate/compress |
| pdfplumber | 0.11.11 | MIT | PDF text extraction |
| Pillow | 13.0.0 | HPND (PIL Software License; metadata declares MIT-CMU) | Image conversion/resize/compress |
| openpyxl | 3.1.5 | MIT | XLSX read/write |
| python-docx | 1.2.0 | MIT | DOCX handling |
| python-multipart | 0.0.34 | Apache-2.0 | Multipart upload parsing |
| httpx | 0.29.0 | BSD-3-Clause | HTTP client (tests) |
| pytest | 9.2.0 | MIT | Test runner |
| pytesseract | 0.3.13 | Apache-2.0 | Python wrapper for Tesseract OCR |
| Next.js | 15.5.28 | MIT | Web frontend framework |
| React | 19.3.1 | MIT | Web frontend UI |
| Tailwind CSS | 3.4.16 | MIT | Web frontend styling |

## License

MIT — see [LICENSE](LICENSE). Third-party dependencies keep their own
licenses (table above).
