# OpenConvert — Deployment

## Environments

| Environment | How to run | DB / queue / Office → PDF |
| --- | --- | --- |
| Local VM (this machine) | venv + uvicorn (below) | SQLite, synchronous jobs, Office → PDF via local LibreOffice |
| Production (Docker host) | `docker compose up` | Postgres 16, Redis 7, Gotenberg 8 |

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
> commands below apply.

On any machine with Docker Compose v2:

```bash
cp .env.example .env
# Edit .env: set SECRET_KEY (openssl rand -hex 32) and POSTGRES_PASSWORD
docker compose up --build -d
docker compose ps            # all services healthy
docker compose logs -f api
# API: http://localhost:8000, Web: http://localhost:3000
```

The compose file defines healthchecks for postgres, redis, gotenberg,
and the api; `api` and `web` only start once their dependencies are
healthy. Data lives in named volumes (`postgres_data`, `redis_data`,
`storage_data`) so `docker compose down` does not delete it; use
`docker compose down -v` only if you intend to wipe data.

## Backups

- **Postgres:** `docker compose exec postgres pg_dump -U openconvert openconvert > backup.sql`
  (restore with `psql`). Schedule nightly dumps and keep them off-host.
- **Storage volume:** back up `storage_data` (uploads/outputs) alongside
  the DB dump; job records reference files by id, so the two must be
  consistent. Retention (`RETENTION_HOURS=1`) means most files are
  short-lived — back up the DB, not the transient file store, unless
  you raise retention.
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
  running), and Gotenberg health in production.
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
