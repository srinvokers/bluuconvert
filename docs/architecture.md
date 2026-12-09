# OpenConvert — Architecture

## Overview

OpenConvert is a self-hosted file-conversion service: a FastAPI backend
(`apps/api`), a Next.js frontend (`apps/web`), and a static fallback
frontend served by the API itself. Users upload a file, pick a target
format, and download the result. Jobs are tracked by id and can be
retried or deleted.

## Components

```
apps/web (Next.js 15) ──► apps/api (FastAPI) ──► converters
      ▲                        │                     │
      │ static fallback        │ jobs.db (SQLite)    ├─ Pillow (images)
      │ served at /            │ storage/uploads     ├─ pypdf / pdfplumber (PDF)
      └────────────────────────┘ storage/outputs    ├─ openpyxl (spreadsheets)
                                                      └─ headless LibreOffice (Office → PDF, local VM
                                                          and api Docker image)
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
| DOCX/XLSX/PPTX → PDF | headless LibreOffice (local VM and api Docker image) |
| JPG/PNG → TXT, PDF → searchable PDF | Tesseract 5.3.4 via pytesseract (`ind+eng`) |
| PDF watermark / page numbers / extract / delete pages / extract images | pypdf + reportlab |

Unknown pairs return 400; pairs needing a service that is not
installed (e.g. OCR without Tesseract) return **501** (see
`docs/supported-formats.md`).

## Storage: SQLite + local disk everywhere

- **Local VM dev (this machine):** jobs are stored in a SQLite file
  (`apps/api/jobs.db`, overridable with `OPENCONVERT_DB_PATH`) and
  files under `storage/uploads` / `storage/outputs` (overridable with
  `STORAGE_PATH`).
- **Production (`docker-compose.yml`):** the same code runs in
  containers — the api image bundles LibreOffice and Tesseract, and
  the SQLite DB + storage live together in the `storage_data`
  volume. There is no Postgres, Redis, or Gotenberg: the code has no
  clients for them and never reads `DATABASE_URL` / `REDIS_URL` /
  `GOTENBERG_URL`.

## Queue fallback

Conversion jobs run **synchronously in the request** in the VM (no
Redis worker). The same job record shape is used in both modes, so
when Redis is present the API can enqueue instead of executing inline
and a worker picks the job up. The synchronous path is the fallback,
not a separate code path: if enqueueing fails, the API executes the
job inline and marks the job accordingly.

> Note: as of this version the enqueue path is not wired up — jobs
> always run synchronously in-request and the worker in
> `workers/conversion-worker` has no callers. The queue remains a
> planned extension, not runtime behaviour.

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

## Job queue & dashboard

### List endpoint

`GET /api/v1/conversions` lists conversion jobs, newest first
(`created_at DESC`). It is implemented in `apps/api/routers/jobs.py`
(`db.list_jobs` / `db.count_jobs` in `apps/api/services/db.py`).

| Query param | Default | Behaviour |
| --- | --- | --- |
| `status` | — | Optional filter; one of `pending`, `processing`, `completed`, `failed`. Any other value → **422**. |
| `limit` | `50` | Clamped to 1..100; the response echoes the effective value. |
| `offset` | `0` | Clamped to >= 0. |

Response shape:

```json
{"total": 12, "limit": 50, "offset": 0, "jobs": [<job_view>, ...]}
```

`total` counts all jobs matching the `status` filter (before
pagination). Each item is the same `job_view` as
`GET /api/v1/conversions/{job_id}`: `id`, `status`, `source_format`,
`target_format`, `engine`, `original_filename`, `error_message`,
`created_at`, `completed_at`, plus `output_filename` / `download_url`
when the job completed. `GET /conversions` (list) and
`GET /conversions/{job_id}` (single job) are distinct routes and both
work; the list router is registered after the conversions router in
`apps/api/main.py`.

### Job statuses

- `pending` — job record created, conversion not started yet.
- `processing` — conversion running (synchronous in the VM; a job is
  only observable in this state briefly, or while a worker holds it).
- `completed` — conversion succeeded; the output is downloadable via
  `download_url`.
- `failed` — conversion failed; `error_message` holds the backend's
  error verbatim (e.g. `unsupported conversion: jpg -> mp4`).

### Retry semantics

`POST /api/v1/conversions/{job_id}/retry` re-runs a job from the
stored original upload, using the same target format and default
options. It does **not** invent a success: if the conversion fails
again (e.g. the pair is unsupported), the endpoint returns the same
error status as a fresh conversion (422 for a conversion error, 501
for an unsupported engine) and the job stays `failed` with an updated
`error_message`. Unknown id → 404; original upload expired or removed
→ 410.

### Dashboard (static fallback frontend)

The "Riwayat" (history) section of the static fallback page
(`apps/web/static/index.html` + `app.js`, served at `/` by the API)
fetches `GET /api/v1/conversions?limit=20` on load and renders the job
list newest first, each card showing status badge, file name,
`source → target` formats and created time. A failed job shows its
error message and a **Retry** button that calls
`POST /api/v1/conversions/{id}/retry` and refreshes the list. A
"Muat ulang" (Refresh) button re-fetches the list on demand. If the
API list request fails (API offline), the section falls back to the
existing localStorage history (`oc-history`) instead of breaking; the
"Hapus riwayat" button still clears only that local history. The
Next.js app (`apps/web/src`) is out of scope for this view.
