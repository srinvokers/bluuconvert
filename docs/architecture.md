# OpenConvert — Architecture

## Overview

OpenConvert is a self-hosted file-conversion service: a FastAPI backend
(`apps/api`), a Next.js frontend (`apps/web`), and a static fallback
frontend served by the API itself. Users upload a file, pick a target
format, and download the result. Jobs are tracked by id and can be
retried or deleted.

## Components

```
apps/web (Next.js 14) ──► apps/api (FastAPI) ──► converters
      ▲                        │                     │
      │ static fallback        │ jobs.db (SQLite)    ├─ Pillow (images)
      │ served at /            │ storage/uploads     ├─ pypdf / pdfplumber (PDF)
      └────────────────────────┘ storage/outputs    ├─ openpyxl (spreadsheets)
                                                      └─ headless LibreOffice (Office → PDF, local VM;
                                                          Gotenberg in Docker/production)
```

### API (`apps/api`)

- `main.py` — FastAPI app factory, mounts routers, serves the static
  fallback frontend at `/`, health endpoint.
- `routers/` — one router per resource: `files`, `conversions`, `pdf`,
  `images`, `formats`.
- `services/` — conversion logic, split by domain:
  - `router.py` — the **conversion router**: given `(source_format,
    target_format)` it picks the engine (adapter) or raises
    `UnsupportedConversion` / `DockerRequired` (501).
  - `magic.py` — magic-byte sniffing of uploads (see `docs/security.md`).
  - `storage.py` — randomized filenames, retention cleanup.
  - `images.py`, `pdf_tools.py`, `spreadsheets.py` — engine adapters.

### Conversion router / adapters

Each adapter exposes the same shape: `convert(input_path, output_path,
options) -> None` and raises `ConversionError` on failure. The router
maps pairs to adapters:

| Pair | Adapter |
| --- | --- |
| image ↔ image (JPG/PNG/WEBP), image → PDF | Pillow |
| PDF → TXT | pdfplumber / pypdf |
| PDF merge/split/rotate/compress | pypdf |
| CSV ↔ XLSX | openpyxl / csv |
| DOCX/XLSX/PPTX → PDF | headless LibreOffice (local VM) / Gotenberg (Docker) |
| JPG/PNG → TXT, PDF → searchable PDF | Tesseract 5.3.4 via pytesseract (`ind+eng`) |
| PDF watermark / page numbers / extract / delete pages / extract images | pypdf + reportlab |

Unknown pairs return 400; pairs needing a service that is not
installed (e.g. OCR without Tesseract) return **501** (see
`docs/supported-formats.md`).

## Storage: SQLite in the VM vs Postgres in compose

- **Local VM dev (this machine):** jobs are stored in a SQLite file
  (`jobs.db`) and files under `storage/uploads` / `storage/outputs`.
  No Postgres, Redis, or Docker is available in this VM, so the dev
  flow deliberately avoids them.
- **Production (`docker-compose.yml`):** Postgres 16 holds job records,
  Redis 7 is the job queue, Gotenberg 8 does Office → PDF, and a shared
  `storage_data` volume holds files. The API reads the same
  `DATABASE_URL` / `REDIS_URL` / `GOTENBERG_URL` env vars in both modes;
  only the values change.

## Queue fallback

Conversion jobs run **synchronously in the request** in the VM (no
Redis worker). The same job record shape is used in both modes, so
when Redis is present the API can enqueue instead of executing inline
and a worker picks the job up. The synchronous path is the fallback,
not a separate code path: if enqueueing fails, the API executes the
job inline and marks the job accordingly.

## Frontend

- **Next.js app** (`apps/web`): the full UI — drag-and-drop upload,
  format picker, job cards, dark mode, i18n. Run with `npm run dev`.
- **Static fallback frontend:** a plain HTML/JS page served by the API
  at `/`. It works with no build step and no Node, so the service is
  usable in the VM (where the Next.js build may not be available) and
  as a degraded mode if the Next.js app is down. It calls the same
  `/api/v1/*` endpoints.

## Retention & cleanup

Uploads and outputs live under `STORAGE_PATH` (default `./storage`)
and are deleted after `RETENTION_HOURS` (default 1) by a cleanup pass
(see `docs/security.md`). Job records for deleted files return 404 on
download.
