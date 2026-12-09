# BluuConvert — API Reference

Base URL: `http://localhost:8000` — all endpoints are under `/api/v1`
unless noted. Responses are JSON unless the endpoint returns a file.

## Health & discovery

### `GET /api/v1/health`

```json
// 200 OK
{
  "status": "ok",
  "version": "0.1.0",
  "engines": {
    "pdf": "available (pypdf 7.3.1)",
    "pdf_render": "available (pypdfium2)",
    "pdf_tables": "available (pdfplumber)",
    "image": "available (Pillow 13.0.0)",
    "spreadsheet": "available (openpyxl 3.1.5)",
    "ocr": "available (tesseract 5.5.0)",
    "office_pdf": "available (LibreOffice)"
  }
}
```

### `GET /api/v1/formats`

Lists every supported source/target format pair. Entries use
`source` / `target` / `engine` / `status`; `status` is always
`"supported"` in this deployment (there is no Gotenberg and no
docker-only pair — the api image bundles LibreOffice and Tesseract).

```json
// 200 OK
{
  "formats": [
    { "source": "jpg", "target": "png", "engine": "image", "status": "supported" },
    { "source": "docx", "target": "pdf", "engine": "office", "status": "supported" }
  ]
}
```

### `GET /api/v1/capabilities`

What this deployment can actually do.

```json
// 200 OK
{
  "version": "0.1.0",
  "engines": { "...": "..." },
  "queue": "none (jobs are processed synchronously in-process)",
  "storage": "local disk under storage/ (uploads/outputs), SQLite jobs.db",
  "limits": { "max_upload_bytes": 26214400, "file_ttl_seconds": 3600 },
  "supported_pairs": [["csv", "xlsx"], ["docx", "pdf"]],
  "docker_required_pairs": []
}
```

`limits` reports the configured values (`MAX_FILE_MB`, default 25,
and `RETENTION_HOURS`, default 1), not hardcoded ones.

## Files

### `POST /api/v1/files/upload`

Multipart upload. Field: `file`.

```bash
curl -F "file=@sample.jpg" http://localhost:8000/api/v1/files/upload
```

```json
// 200 OK
{ "file_id": "a1b2c3d4", "original_filename": "sample.jpg", "size_bytes": 1305, "mime_type": "image/jpeg", "source_format": "jpg" }
```

Errors: `422` corrupt/empty/unsupported file, `413` over `MAX_FILE_MB`.
(Verified: validation failures return `422`, e.g.
`{"detail": "empty file"}`, `{"detail": "file exceeds 25 MB limit (...)"}`.)

### `GET /api/v1/files/{id}/download`

Downloads the originally uploaded file (or a conversion output).
`404` if the id is unknown; `410` if the record exists but the file
was already cleaned up (past the retention window). `DELETE
/api/v1/files/{id}` deletes the file immediately and returns
`{"deleted": true, "file_id": "<id>"}`.

## Conversions

### `POST /api/v1/conversions`

Multipart: `file` + `target_format` (form field, e.g. `png`).

```bash
curl -F "file=@sample.jpg" -F "target_format=png" \
  http://localhost:8000/api/v1/conversions
```

```json
// 200 OK
{
  "id": "59513616786b4b9987bc0bf7b0072046",
  "status": "completed",
  "source_format": "jpg",
  "target_format": "png",
  "engine": "image",
  "original_filename": "sample.jpg",
  "error_message": null,
  "created_at": "2026-12-09T00:52:44.985163+00:00",
  "completed_at": "2026-12-09T00:52:45.020906+00:00",
  "output_filename": "sample.png",
  "download_url": "/api/v1/files/<id>/download",
  "output_file_id": "<id>",
  "warning": null,
  "extra": {}
}
```

`status` is `pending` / `processing` / `completed` / `failed`
(never `done` or `success`). Conversions run synchronously: the
`POST` itself waits for the conversion (up to the 60 s OCR / 120 s
LibreOffice timeouts), so the response usually already is the
completed job. The options the job was created with (`quality`,
`width`, `height`, `pages`) are stored on the job, so a later retry
re-runs with the same options.

Errors: `422` — unsupported pair, corrupt file, empty file.
`413` — file over the size limit. `429` — over the upload rate
limit (10/min/IP).
- `501` — the pair needs a service that is not installed in this
  deployment, e.g. OCR without Tesseract:
  ```json
  { "detail": "OCR requires Tesseract, which is not installed in this deployment. Install tesseract-ocr (or run the api Docker image, which bundles it) to enable it." }
  ```

### `GET /api/v1/conversions/{id}`

Returns the job record (`id`, `status`, `source_format`,
`target_format`, `engine`, `original_filename`, `error_message`,
`created_at`, `completed_at`, plus `output_filename`,
`download_url` and `output_file_id` when done).
`404` for an unknown id.

### `GET /api/v1/conversions`

Lists jobs, newest first. Query params: `status` (`pending` /
`processing` / `completed` / `failed`), `limit` (1–100, default
50), `offset` (default 0). Returns `{"total", "limit", "offset",
"jobs": [...]}` where each job has the shape above.

### `POST /api/v1/conversions/{id}/retry`

Re-runs a failed job with the options it was created with. Returns
the updated job record. `410` when the original upload has expired
or been removed.

### `DELETE /api/v1/conversions/{id}`

Deletes the job and its stored files. Returns
`{"deleted": true, "job_id": "<id>"}`. Subsequent downloads return
`404` (unknown id) or `410` (expired).

## PDF tools

All take multipart `file` (and extra fields as noted) and return a
file result — `{"file_id", "output_filename", "download_url",
"mime_type", "size_bytes", "warning", "extra"}` — not a job record.
No job row is created for PDF-tool calls.

- `POST /api/v1/pdf/merge` — `file` (multiple, 2–10 files) → one merged PDF.
  Total input size is capped at 100 MB (`MAX_TOTAL_INPUT_MB`); over
  it is `413`.
- `POST /api/v1/pdf/split` — `file` + `pages` (e.g. `1-2,4`) → split PDFs.
- `POST /api/v1/pdf/compress` — `file` → smaller PDF.
- `POST /api/v1/pdf/rotate` — `file` + `angle` (`90`/`180`/`270`) → rotated PDF.
- `POST /api/v1/pdf/ocr` — `file` → searchable PDF (Tesseract,
  langs `ind+eng`). Returns 501 only when Tesseract is not installed.
- `POST /api/v1/pdf/extract-text` — `file` → `{"text", "chars",
  "truncated", "source_filename"}`. The text is capped at 1,000,000
  characters (`truncated: true` when capped); for the full text use
  PDF → TXT conversion instead.
- `POST /api/v1/pdf/watermark` — `file` + `text` (required, ≤200
  chars) + `opacity` (0.1–1.0, default 0.3) + `position`
  (`diagonal`/`footer`, default `diagonal`) → watermarked PDF.
- `POST /api/v1/pdf/page-numbers` — `file` + `format` (`"N"` or
  `"Page N of M"`, default `"Page N of M"`) → PDF with footer numbers.
- `POST /api/v1/pdf/extract-pages` — `file` + `pages` (e.g. `"1,3"`,
  `"2-4"`, 1-based, order preserved) → PDF with only those pages.
- `POST /api/v1/pdf/delete-pages` — `file` + `pages` (same syntax;
  cannot delete all pages) → PDF without those pages.
- `POST /api/v1/pdf/extract-images` — `file` → ZIP of embedded images;
  404 when the PDF has no images.

## Image tools

- `POST /api/v1/images/convert` — `file` + `target_format` (`jpg` /
  `png` / `webp` / `pdf`) → converted image.
- `POST /api/v1/images/resize` — `file` + `width` and/or `height`
  (at least one required; each ≤4096 px) → resized image.
- `POST /api/v1/images/compress` — `file` + `quality` (1–100) → smaller image.

## Error shape

Errors are JSON: `{ "detail": "<message>" }` with the HTTP status
above. Validation failures from FastAPI use its standard `detail`
array.

## Batch conversions

### `POST /api/v1/conversions/batch`

Convert many files to one target format in a single request.
Multipart: repeat the `files` field once per file, plus one
`target_format` form field (e.g. `txt`). The same optional fields as
the single conversion are accepted: `quality`, `width`, `height`,
`pages`. At most 10 files per batch, and the total input size is
capped at 100 MB (`MAX_TOTAL_INPUT_MB`) — over either is `422` /
`413` respectively, before any conversion runs. Each file is
validated and stored with the same checks as a single upload (magic
bytes, 25 MB limit, Office zip-bomb bounds, no path traversal),
gets its own job row, and is converted with the same engine as a
single conversion; conversions run concurrently in a threadpool.

```bash
curl -F "files=@a.pdf" -F "files=@b.docx" -F "target_format=txt" \
  http://localhost:8000/api/v1/conversions/batch
```

```json
// 200 OK — at least one file succeeded
{
  "target_format": "txt",
  "succeeded": 2,
  "failed": 1,
  "results": [
    {
      "original_filename": "a.pdf",
      "status": "completed",
      "job_id": "job-123",
      "output_filename": "a.txt",
      "download_url": "/api/v1/files/<id>/download"
    },
    {
      "original_filename": "bad.bin",
      "status": "failed",
      "job_id": "job-456",
      "error": "unsupported file extension '.bin'"
    }
  ],
  "zip_file_id": "<id>",
  "zip_filename": "bluuconvert-batch-<id8>.zip",
  "zip_download_url": "/api/v1/files/<id>/download"
}
```

Per-file failure semantics: a file that fails validation or
conversion is recorded as a `failed` job (check it with
`GET /api/v1/conversions/{job_id}` — `status` is `failed` and
`error_message` holds the reason) and listed in `results` with its
`error`. It never silently disappears and never aborts the other
files. A per-file `warning` from the converter is included when
present. When two outputs would share a name inside the ZIP (e.g.
`sample.pdf` and `sample.docx` both become `sample.txt`), later
entries are de-duplicated as `sample (2).txt`. The ZIP itself is a
registered output file, downloadable at `zip_download_url`
(`application/zip`); each successful output is also downloadable
individually via its own `download_url`.

If every file fails there is no ZIP and the response is an error with
the same `results` list in the body: `422` in general, or `501` when
every failure is "not available in this deployment" (e.g. a missing
engine). An empty file list is `422`.
