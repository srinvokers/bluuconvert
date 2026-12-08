# OpenConvert — Security

## Threat model

OpenConvert accepts arbitrary user-uploaded files and converts them.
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
with `400` before any parser touches it. See
`tests/unit/test_magic_bytes.py` and `tests/integration/test_api_conversions.py`
(`corrupt.bin` is rejected).

### 2. Size limit

Uploads over `MAX_FILE_MB` (default 25) are rejected with `413`
before being written to disk where possible. The limit is enforced
in the API layer, not only in the reverse proxy.

### 3. Randomized filenames

Uploaded and generated files are stored under server-generated random
ids (e.g. `uuid4` hex), never the user-supplied filename. The original
filename is stored only as metadata. This prevents path traversal
(`../`), overwrite collisions, and information leakage through
predictable URLs.

### 4. No shell execution on uploads

Conversion is done only through in-process libraries (Pillow, pypdf,
openpyxl) or the Gotenberg HTTP API. Uploaded files are **never**
passed to a shell, never executed, and never used as a command-line
argument to an external binary. LibreOffice is only ever invoked
inside the Gotenberg container, on files Gotenberg itself received
over HTTP.

### 5. Temporary-file cleanup

- Uploads live in `storage/uploads/`, outputs in `storage/outputs/`.
- Files older than `RETENTION_HOURS` (default 1) are deleted by a
  cleanup pass; deleting a job (`DELETE /api/v1/conversions/{id}`)
  deletes its files immediately.
- Downloads of cleaned-up jobs return `404`, never a stale file.

### 6. HTTP headers

The API should be served behind headers including at least:
`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Content-Security-Policy` appropriate to the frontend, and
`Referrer-Policy: no-referrer`. File downloads are served with
`Content-Disposition: attachment` so browsers don't render
user-controlled content inline.

### 7. Rate limiting (note)

Rate limiting is **not implemented in this phase** — there is no
Redis in the VM dev flow to back a limiter. In production
(`docker-compose.yml`), put the API behind a reverse proxy (e.g.
Caddy/nginx) with per-IP rate limits on `POST /api/v1/*`, and/or add
a Redis-backed limiter (e.g. `slowapi`) to the API. Until then, the
`MAX_FILE_MB` limit and retention cleanup are the main
exhaustion mitigations.

### 8. Secrets

- `SECRET_KEY` and database passwords come from `.env` (see
  `.env.example`); `.env` is gitignored and must never be committed.
- No credentials are logged. Upload contents are never logged.
