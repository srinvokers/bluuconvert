# BluuConvert — Security

## Threat model

BluuConvert accepts arbitrary user-uploaded files and converts them.
The main risks are: malicious files exploiting parsers, path
traversal / overwrite via crafted filenames, disk exhaustion from
large uploads, and converted output leaking another user's file.

## Controls

### 1. Magic-byte validation (not extension trust)

Uploaded files are sniffed by their leading bytes, never trusted by
extension or client-sent MIME type:

| Type | Magic bytes |
| --- | --- |
| JPEG | `FF D8 FF` |
| PNG | `89 50 4E 47` |
| WEBP | `RIFF....WEBP` |
| PDF | `%PDF` (`25 50 44 46`) |
| XLSX / DOCX / PPTX | `PK\x03\x04` (ZIP container) |
| CSV / TXT | printable text, no NUL bytes |

A file whose magic bytes don't match a supported type is rejected
with `422` before any parser touches it. See
`tests/unit/test_magic_bytes.py` and `tests/integration/test_api_conversions.py`
(`corrupt.bin` is rejected). BMP detection requires a real BMP
header (14-byte file header + DIB header + sane data offset), not
just the 2-byte `BM` prefix, so a text file starting with "BM"
does not pass as a bitmap. Text detection accepts UTF-8, with a
latin-1 fallback for legacy-encoded CSV/TXT (printable characters
only, no NUL bytes), so a latin-1 CSV is not rejected at upload.

### 2. Size limits

Uploads over `MAX_FILE_MB` (default 25) are rejected with `413`.
The body is read in chunks and the read aborts just past the limit,
so a multi-GB body is rejected without buffering it all into RAM
(see `apps/api/services/uploads.py`). The limit is enforced in the
API layer, not only in the reverse proxy.

Multi-file requests have a total-input cap on top of the per-file
cap: a batch conversion or a PDF merge whose inputs total over
`MAX_TOTAL_INPUT_MB` (default 100 MB) is rejected with `413`
before any conversion runs (see `apps/api/routers/batch.py`,
`apps/api/routers/pdf_ops.py`).

Office files (docx/xlsx/pptx) are ZIP containers, so the central
directory is inspected before LibreOffice or any parser reads the
file: at most 1000 entries, at most 200 MB uncompressed in total,
and a compression ratio of at most 100:1 — a zip bomb (or a
corrupt container) is rejected with `422` (see
`packages/validators/files.py`).

### 3. Randomized filenames

Uploaded and generated files are stored under server-generated random
ids (e.g. `uuid4` hex), never the user-supplied filename. The original
filename is stored only as metadata. This prevents path traversal
(`../`), overwrite collisions, and information leakage through
predictable URLs.

### 4. No shell execution on uploads, except the guarded LibreOffice path

Conversion is done only through in-process libraries (Pillow, pypdf,
openpyxl, openpyxl/python-docx for Office text) or the guarded
LibreOffice subprocess below. Uploaded files are **never**
executed and never used as a shell command. The one exception,
enabled by the user on 2026-12-08, is headless LibreOffice for
Office → PDF (`services/conversion-router/adapters/office_adapter.py`):

- `subprocess.run` with a fixed argument list, `shell=False`; the
  user-supplied filename never reaches the command line (the file is
  copied to a fresh temp dir under a uuid name first).
- A private LibreOffice user profile per conversion, so parallel jobs
  cannot share a profile lock. The profile sets macro security to its
  highest level (`MacroSecurityLevel` 3), so no document macro can run.
- Hard timeout (default 120s, env `BLUUCONVERT_OFFICE_TIMEOUT`,
  clamped to 5–600s; a bad value falls back to the default instead of
  crashing startup).
- Output is validated as a real PDF (`%PDF-` magic, ≥1 page via pypdf)
  before it is accepted; failures return an error, never a fake PDF.
- Headless `--convert-to pdf` does not execute document macros.

In Docker/production, Office → PDF uses the same guarded
subprocess path — the api image bundles LibreOffice, so there is no
separate conversion service (no Gotenberg; the code has no clients
for it).

OCR is a second guarded subprocess path: `pytesseract` invokes the
`tesseract` binary with a fixed argument list (`shell=False`, fixed
`ind+eng` language flag, server-generated temp file paths only);
blank input yields an error, never invented text. Each Tesseract call
is bounded by a per-call timeout (env `BLUUCONVERT_OCR_TIMEOUT`,
default 60s, clamped to 5–600s), and OCR of a PDF is capped at 100
pages. In the Docker image Tesseract is installed in the image; on a
bare VM it is an apt install that may not survive a VM reset (see
`docs/deployment.md`).

### 5. Temporary-file cleanup

- Uploads live in `storage/uploads/`, outputs in `storage/outputs/`.
- Files older than `RETENTION_HOURS` (default 1) are deleted by a
  cleanup pass that runs on startup and every ~15 min as an
  in-process background task; the pass deletes the expired files
  from disk **and** their expired job/file rows from SQLite
  (`apps/api/main.py`, `apps/api/services/db.py`).
- Deleting a job (`DELETE /api/v1/conversions/{id}`)
  deletes its files immediately.
- Downloads of cleaned-up jobs return `410` when the record still
  exists but the file is gone (`404` only when the id is unknown),
  never a stale file.

### 6. HTTP headers

The API sets these itself (`SecureHeadersMiddleware` in
`apps/api/main.py`): `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, a restrictive same-origin
`Content-Security-Policy`, `Strict-Transport-Security`
(`max-age=31536000; includeSubDomains` — only meaningful behind
HTTPS, harmless on plain HTTP), `Permissions-Policy`
(`camera=(), microphone=(), geolocation=()`), and
`Referrer-Policy: no-referrer`. File downloads are served with
`Content-Disposition: attachment` so browsers don't render
user-controlled content inline.

### 7. Rate limiting

A basic in-memory limiter runs in the API (`apps/api/services/
rate_limit.py`): 10 upload POSTs per minute per IP (HTTP 429 over
the limit) on `POST /api/v1/files/upload`, `/conversions`,
`/conversions/batch`, `/images/*` and `/pdf/*`, plus a cap of 4
concurrent conversions. It is process-local and resets on restart;
stale per-IP entries are pruned on every check and the number of
tracked IPs is capped, so the limiter state cannot grow without
bound. In multi-replica production, still put the API behind a
reverse proxy (e.g. Caddy/nginx) with per-IP rate limits on
`POST /api/v1/*`, and/or add a Redis-backed limiter (e.g.
`slowapi`).

### 8. Secrets

There is no database password in this project: job metadata lives
in SQLite (no database server), and `docker-compose.yml` defines no
`POSTGRES_PASSWORD` or `DATABASE_URL` — the Postgres config was
removed entirely in PR #1 (2026-12-09). `.env` is gitignored and
must never be committed. (There is no `SECRET_KEY` in this project:
nothing uses one, so it was removed from compose and `.env.example`
rather than kept as dead config.)
- No credentials are logged. Upload contents are never logged.

## Audit findings (Phase 5, 2026-12-09)

Full read-only audit of the code at commit `041eb89`, with live
exploitation attempts where safe. `pip-audit` on
`apps/api/requirements.txt`: **no known vulnerabilities** (41 deps).
`npm audit` could **not** run — the registry blocks it
(`403 policy_denied`), so the JS assessment is version/advisory
based only. A secrets scan of the repo and full git history
(`ghp_`, `github_pat_`, `AKIA…`, `sk-…`, private-key markers,
`SECRET_KEY`, `POSTGRES_PASSWORD`) found only placeholders in
`.env.example` and compose defaults — no real secrets.

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| C1 | Critical | `POST /images/resize` with width/height 100000 killed the server (10¹⁰ px, ~30 GB); no bounds, ran on the event loop | Fixed — dims clamped (≤4096/side, ≤50 MP), 422 otherwise, runs in `to_thread` |
| H1 | High | Pillow decompression bomb: 144 MP PNG (435 KB) converted fine, only a warning; no dimension check | Fixed — images >50 MP / >8192 px per side rejected, `MAX_IMAGE_PIXELS` set, bomb error → 422 |
| H2 | High | No rate limit, no batch file-count cap, most sync PDF/image endpoints blocked the event loop | Fixed — 10 uploads/min/IP (429 over), batch ≤10 files, 4-slot conversion semaphore, sync calls moved to `to_thread` |
| H3 | High | Next.js 14.2.35 has no patch for Oct 2026 advisories (CVE-2026-96889 Image Optimization RCE, CVE-2026-94482 Server Actions DoS); fixed only in 15.5.28 / 16.4.1 | Fixed (Phase 6, 2026-12-09) — migrated to Next.js 15.5.28 + React 19.3.1; zero source-code changes, `npm run build` / `tsc --noEmit` pass, homepage serves 200 |
| H4 | High | PDF OCR/render renders all pages at 300 dpi with no cap; a 300-page scan is ~5 min CPU with no total timeout | Fixed — OCR/render capped at 100 pages, text ops at 1000 (422 over) |
| H5 | High | Upload size checked only after the full body was read into RAM; a multi-GB body would be fully buffered | Fixed — streaming read, aborts just past 25 MB |
| M1 | Medium | `parse_pages` bare `int()` — `pages=abc` returned HTTP 500 | Fixed — wrapped in `ConversionError` (422) |
| M2 | Medium | `_is_text` only checked NULs in the first 4096 bytes; binary files with NULs past that offset passed as text | Fixed — NUL/UTF-8 checked over the whole payload |
| M3 | Medium | Temp retention was 1 h in name only: purge ran only on startup, expired DB rows never deleted | Fixed — purge every ~15 min (files + job rows) plus startup purge |
| M4 | Medium | Missing CSP, HSTS, Permissions-Policy headers | Fixed — all three added in `SecureHeadersMiddleware` |
| M5 | Medium | LibreOffice profile had no macro-security setting; "macros never run" rested on headless behaviour alone | Fixed — per-job profile sets `MacroSecurityLevel` 3 (highest); conversions re-verified |
| M6 | Medium | Library exception strings (temp paths, LibreOffice stderr) returned to clients verbatim | Fixed — generic client messages; full detail server-side logs only |
| M7 | Medium | `POSTGRES_PASSWORD` defaulted to public `change-me`; `SECRET_KEY` was dead config | Fixed at the time — compose failed if unset; `SECRET_KEY` removed. Superseded 2026-12-09 (PR #1): Postgres was removed from compose entirely, so no `POSTGRES_PASSWORD` / `DATABASE_URL` exists anymore |
| L1 | Low | `GET /docs` and `/openapi.json` are public | Accepted risk — no secrets in the schema; disable docs in production if the API is exposed |
| L2 | Low | Oversize returned 422, docs said 413 | Fixed — oversize now returns 413 |
| L3 | Low | Unguarded `int()` on `BLUUCONVERT_OFFICE_TIMEOUT` crashed startup on a bad value | Fixed — clamped-parse, bad value falls back to 120 |
| L4 | Low | Docs claimed OCR had no timeout (stale since Phase 4) | Fixed — docs updated |
| L5 | Low | `safe_basename` did not split `\` on POSIX | Fixed — backslashes normalised before `Path.name` |

Verified safe, no finding: path traversal (uuid storage, `..` in
filenames neutralised), ZIP-slip (no `extract`/`extractall`;
batch ZIP uses server-generated names), XXE/billion-laughs in
tested docx/xlsx paths (entity dropped / rejected by openpyxl),
SQL injection (all queries `?`-parameterised), subprocess
invocations (fixed argv, `shell=False`, timeouts, per-job temp
dirs), CORS (no `CORSMiddleware`; preflight returns 405 — the
frontend uses Next.js rewrites).
