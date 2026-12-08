# OpenConvert — Deployment

## Environments

| Environment | How to run | DB / queue / Office → PDF |
| --- | --- | --- |
| Local VM (this machine) | venv + uvicorn (below) | SQLite, synchronous jobs, Office → PDF via local LibreOffice |
| Production (Docker host) | `docker compose up` | SQLite + local disk, Office → PDF via LibreOffice in the api image, OCR via Tesseract in the api image |

## Local VM (development)

Docker, Postgres, Redis, and Gotenberg are **not
available** in this VM (verified 2026-12-08: `docker: command not
found`, no `psql`/`redis-server` binaries). Tesseract **is** installed
(5.3.4, langs eng/ind, via apt on 2026-12-08 — see below), so OCR
works in the VM. Office → PDF runs via the locally installed headless
LibreOffice 24.2.7.2 (enabled by the user on 2026-12-08; see
`docs/security.md` §4 for the subprocess safeguards).

```bash
# Reinstall Tesseract after a VM restart (apt installs do not persist;
# only ~ survives). Needed for OCR; without it /api/v1/pdf/ocr returns 501.
sudo apt-get update && sudo apt-get install -y \
  tesseract-ocr tesseract-ocr-eng tesseract-ocr-ind
tesseract --version   # expect 5.3.4, langs eng/ind
```

```bash
cd ~/workspace/openconvert
python3 -m venv .venv
source .venv/bin/activate
pip install -r apps/api/requirements.txt
pip install pytest            # for tests only
cp .env.example .env          # optional; defaults work for local dev
uvicorn apps.api.main:app --reload --port 8000
# API: http://localhost:8000  (static fallback frontend at /)
# Docs: http://localhost:8000/docs
```

Next.js dev frontend (needs Node):

```bash
cd apps/web
npm install
npm run dev                   # http://localhost:3000
```

Run tests:

```bash
python tests/fixtures/generate_fixtures.py
pytest -v
```

## Production (Docker host)

> Note: `docker-compose.yml` was written but **never run in this VM**
> (no Docker here). It is intended for a Docker host, where the
> commands below apply — please verify the build there.

On any machine with Docker Compose v2:

```bash
cp .env.example .env   # optional; defaults work out of the box
docker compose up --build -d
docker compose ps            # both services healthy
docker compose logs -f api
# API: http://localhost:8000, Web: http://localhost:3000
```

The compose file runs two services: `api` (FastAPI, with LibreOffice
and Tesseract installed in its image so Office → PDF and OCR work
with no external services) and `web` (Next.js, which proxies its
`/api/*` calls to the `api` service). `web` only starts once `api`
is healthy. Jobs and files live in the named `storage_data` volume
(the SQLite DB is pointed at the same volume via
`OPENCONVERT_DB_PATH`), so `docker compose down` does not delete
them; use `docker compose down -v` only if you intend to wipe data.

## Backups

- **SQLite + storage volume:** back up the `storage_data` volume —
  it holds both `jobs.db` (job records) and the uploads/outputs, and
  the two must stay consistent. Retention (`RETENTION_HOURS=1`) means
  most files are short-lived — back up the DB, not the transient file
  store, unless you raise retention.
- **VM dev:** `jobs.db` is a single SQLite file — copy it; `storage/`
  is transient.

## Monitoring

- Health endpoint: `GET /api/v1/health` — point your uptime check
  here (compose already healthchecks it every 10s).
- Logs: `docker compose logs -f api web` in production;
  uvicorn stdout in the VM.
- Metrics/alerting are not wired up in this phase. At minimum, alert
  on: health endpoint down, disk usage on the storage volume
  (uploads are capped by `MAX_FILE_MB` but retention cleanup must be
  running).
- To scale: run more `api` replicas behind a load balancer (stateless
  except for the shared storage volume — use shared/object storage
  before scaling past one host).

## OCR timeout and async execution

- **Per-call OCR timeout:** `OPENCONVERT_OCR_TIMEOUT` (seconds,
  default 60, clamped to 5–600; invalid, empty or missing values
  fall back to 60 and never crash startup). The timeout is passed to
  every `pytesseract` call — one call per page for PDFs, one per
  image otherwise. A timed-out call fails the job cleanly with
  `422` and a message like `OCR timed out after 60s on page 2 of 5
  of the PDF (tune OPENCONVERT_OCR_TIMEOUT)` — no invented text,
  no hang.
- **Non-blocking:** `POST /api/v1/conversions` runs the synchronous
  conversion work (including OCR) via `asyncio.to_thread`, and
  `POST /api/v1/pdf/ocr` runs `ocr_pdf_to_searchable_pdf` the same
  way, so the event loop stays responsive for other requests during
  a long OCR.
- **Honest limitation:** OCR is CPU-bound, roughly 1–2s per page.
  The timeout bounds a single Tesseract call, not the whole job —
  a very large scanned PDF still takes ~1–2s per page of CPU-bound
  work in total. The threadpool only keeps other requests
  responsive; it does not make the OCR itself faster.

## Load test (Phase 5, 2026-12-09)

Reproducible script: `scripts/load_test.py`
(`.venv/bin/python scripts/load_test.py --base-url
http://127.0.0.1:8004 --concurrency 10 --jobs 50 --api-pid <pid>`).
Mixed jobs, 50 requests, 10 per kind (jpg→png, pdf→txt,
docx→pdf, pdf→txt-ocr, batch of 3 → txt), on the 4-core VM.
Idle baselines (sequential): jpg→png 0.40 s, pdf→txt 0.33 s,
docx→pdf 3.04 s, pdf→txt-ocr 1.59 s.

| | Concurrency 10 | Concurrency 25 |
| --- | --- | --- |
| Wall / throughput | 157.6 s / 0.32 req/s | 152.8 s / 0.33 req/s |
| Success / failures | 41 / 9 | 40 / 10 |
| jpg→png p50 / p95 | 9.98 / 11.61 s | 39.26 / 55.12 s |
| pdf→txt p50 / p95 | 6.21 / 11.88 s | 43.51 / 49.81 s |
| docx→pdf p50 / p95 | 41.69 / 49.10 s | 75.00 / 87.30 s |
| pdf→txt-ocr p50 / p95 | 50.39 s (9 fail) | 102.31 / 104.77 s (7 fail) |
| API peak RSS | 492 MiB | 530 MiB |
| /health under load p50 / p95 | 0.48 / 3.55 s (idle 0.03 s) | 0.40 / 2.12 s |

OCR failures are the 60 s per-call timeout (`OPENCONVERT_OCR_TIMEOUT`);
at C25 there were also 2× HTTP 500 from `sqlite3.OperationalError:
database is locked` on `update_job`.

**Bottleneck:** CPU saturation + the 8-thread `asyncio.to_thread`
executor. Throughput is flat (0.32 → 0.33 req/s) from C10 to C25 —
the system is saturated and extra concurrency only adds queueing
latency. OCR is the worst scaler (head-of-line blocking: a timed-out
OCR still occupies a thread for 60 s+), LibreOffice is second (one
full `soffice --headless` spawn per conversion). SQLite without WAL
contends under concurrent writers.

**Recommendation: max 4 concurrent conversions on this 4-core VM
(one per core), at most 2 concurrent heavy-engine jobs (OCR or
LibreOffice) at a time.** The Phase 5 rate limiter caps
concurrent conversions at 4 (see `docs/security.md` §7).

**Follow-ups (not done):** enable SQLite WAL + longer
`busy_timeout`; give heavy engines their own bounded semaphore so
one OCR timeout can't stall Pillow/PDF jobs; make `/health`
`async def` so health checks stay truthful under load.
