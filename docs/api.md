# OpenConvert — API Reference

Base URL: `http://localhost:8000` — all endpoints are under `/api/v1`
unless noted. Responses are JSON unless the endpoint returns a file.

## Health & discovery

### `GET /api/v1/health`

```json
// 200 OK
{ "status": "ok" }
```

### `GET /api/v1/formats`

Lists every supported source/target format pair.

```json
// 200 OK
{
  "formats": [
    { "from": "jpg", "to": "png", "engine": "pillow" },
    { "from": "docx", "to": "pdf", "engine": "gotenberg", "requires_docker": true }
  ]
}
```

### `GET /api/v1/capabilities`

What this deployment can actually do (differs between the VM and Docker).

```json
// 200 OK
{
  "docker_available": false,
  "gotenberg_available": false,
  "office_to_pdf": false
}
```

## Files

### `POST /api/v1/files/upload`

Multipart upload. Field: `file`.

```bash
curl -F "file=@sample.jpg" http://localhost:8000/api/v1/files/upload
```

```json
// 200/201 OK
{ "id": "a1b2c3d4", "filename": "sample.jpg", "size": 1305, "mime": "image/jpeg" }
```

Errors: `422` corrupt/empty/unsupported file, `413` over `MAX_FILE_MB`.
(Verified: validation failures return `422`, e.g.
`{"detail": "empty file"}`, `{"detail": "file exceeds 25 MB limit (...)"}`.)

### `GET /api/v1/files/{id}/download`

Downloads the originally uploaded file. `404` if the id is unknown or
the file was cleaned up.

## Conversions

### `POST /api/v1/conversions`

Multipart: `file` + `target_format` (form field, e.g. `png`).

```bash
curl -F "file=@sample.jpg" -F "target_format=png" \
  http://localhost:8000/api/v1/conversions
```

```json
// 200/201 OK
{
  "id": "job-123",
  "status": "done",
  "source_format": "jpg",
  "target_format": "png",
  "download_url": "/api/v1/files/job-123/download"
}
```

Errors: `422` — unsupported pair, corrupt file, empty file, oversized file.
- `501` — the pair needs a service that is not installed in this
  deployment, e.g. OCR without Tesseract:
  ```json
  { "detail": "OCR requires Tesseract, which is not installed in this VM. Install tesseract-ocr (or run the OCR service via Docker) to enable it." }
  ```

### `GET /api/v1/conversions/{id}`

Returns the job record (`id`, `status`, `source_format`,
`target_format`, `download_url` when done, `error` when failed).
`404` for an unknown id.

### `POST /api/v1/conversions/{id}/retry`

Re-runs a failed job. Returns the updated job record.

### `DELETE /api/v1/conversions/{id}`

Deletes the job and its stored files. Returns `204` (or the deleted
job record). Subsequent downloads return `404`.

## PDF tools

All take multipart `file` (and extra fields as noted) and return a job
with a `download_url`, or the file directly — see the response of each
call in practice; the job shape above applies.

- `POST /api/v1/pdf/merge` — `file` (multiple) → one merged PDF.
- `POST /api/v1/pdf/split` — `file` + `pages` (e.g. `1-2,4`) → split PDFs.
- `POST /api/v1/pdf/compress` — `file` → smaller PDF.
- `POST /api/v1/pdf/rotate` — `file` + `angle` (`90`/`180`/`270`) → rotated PDF.
- `POST /api/v1/pdf/ocr` — `file` → searchable PDF (Tesseract 5.3.4,
  langs `ind+eng`). Returns 501 only when Tesseract is not installed.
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

- `POST /api/v1/images/convert` — `file` + `target_format` → converted image.
- `POST /api/v1/images/resize` — `file` + `width` + `height` → resized image.
- `POST /api/v1/images/compress` — `file` + `quality` (1–100) → smaller image.

## Error shape

Errors are JSON: `{ "detail": "<message>" }` with the HTTP status
above. Validation failures from FastAPI use its standard `detail`
array.
