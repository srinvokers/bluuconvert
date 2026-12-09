"""Integration tests against the real FastAPI app (TestClient).

Covers the API contract: health/formats/capabilities, image
conversions (magic-byte verified), PDF->TXT, CSV<->XLSX, rejection of
corrupt/empty/oversized/unsupported uploads, Office -> PDF via LibreOffice,
and download + delete behaviour.

Assertions are written against the documented contract and tolerate
minor shape differences (200 vs 201, "done" vs "completed") but NOT
wrong bytes: converted files must start with the correct magic bytes.
"""
import io
import os

import pytest

from conftest import fixture_path

PNG_MAGIC = bytes.fromhex("89504E470D0A1A0A")
JPG_MAGIC = bytes.fromhex("FFD8FF")
PDF_MAGIC = b"%PDF"


def _convert(client, filename, target_format):
    with open(fixture_path(filename), "rb") as f:
        return client.post(
            "/api/v1/conversions",
            files={"file": (filename, f, "application/octet-stream")},
            data={"target_format": target_format},
        )


def _job_id(resp):
    body = resp.json()
    return body.get("id") or body.get("job_id")


def _download_url(resp):
    body = resp.json()
    url = body.get("download_url") or body.get("downloadUrl")
    if url:
        return url
    jid = _job_id(resp)
    return f"/api/v1/files/{jid}/download"


def _download(client, resp):
    url = _download_url(resp)
    if url.startswith("http"):
        url = "/" + "/".join(url.split("/")[3:])
    return client.get(url)


# --- discovery -------------------------------------------------------

def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json().get("status") == "ok"


def test_formats_lists_image_pairs(client):
    r = client.get("/api/v1/formats")
    assert r.status_code == 200
    body = r.json()
    pairs = body.get("formats") or body.get("pairs") or body
    text = str(pairs).lower()
    assert "jpg" in text and "png" in text


def test_capabilities_reports_office_pdf_available(client):
    r = client.get("/api/v1/capabilities")
    assert r.status_code == 200
    body = r.json()
    engines = body.get("engines", {})
    assert "available" in str(engines.get("office_pdf", "")).lower()
    assert "libreoffice" in str(engines.get("office_pdf", "")).lower()
    assert body.get("limits", {}).get("max_upload_bytes") == 25 * 1024 * 1024
    docker_pairs = body.get("docker_required_pairs") or []
    assert ["docx", "pdf"] not in docker_pairs
    assert ["xlsx", "pdf"] not in docker_pairs
    assert ["pptx", "pdf"] not in docker_pairs


# --- image conversions (magic-byte verified) --------------------------

def test_jpg_to_png_has_png_magic(client):
    r = _convert(client, "sample.jpg", "png")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:8] == PNG_MAGIC


def test_png_to_jpg_has_jpg_magic(client):
    r = _convert(client, "sample.png", "jpg")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:3] == JPG_MAGIC


def test_jpg_to_webp(client):
    r = _convert(client, "sample.jpg", "webp")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == b"RIFF" and b"WEBP" in dl.content[:12]


def test_webp_to_png(client):
    # First make a WEBP via the API, then convert it back to PNG.
    r = _convert(client, "sample.jpg", "webp")
    assert r.status_code in (200, 201), r.text
    webp_bytes = _download(client, r).content
    r2 = client.post(
        "/api/v1/conversions",
        files={"file": ("made.webp", io.BytesIO(webp_bytes), "image/webp")},
        data={"target_format": "png"},
    )
    assert r2.status_code in (200, 201), r2.text
    dl = _download(client, r2)
    assert dl.status_code == 200
    assert dl.content[:8] == PNG_MAGIC


def test_image_to_pdf_has_pdf_magic(client):
    r = _convert(client, "sample.jpg", "pdf")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC


# --- PDF / spreadsheet conversions -----------------------------------

def test_pdf_to_txt_contains_fixture_text(client):
    r = _convert(client, "sample.pdf", "txt")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert b"Hello BluuConvert" in dl.content


def test_csv_to_xlsx_is_zip_container(client):
    r = _convert(client, "sample.csv", "xlsx")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == b"PK\x03\x04"


def test_xlsx_to_csv_contains_rows(client):
    r = _convert(client, "sample.xlsx", "csv")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    text = dl.content.decode("utf-8", errors="ignore")
    assert "alpha" in text and "beta" in text and "gamma" in text


# --- rejection paths --------------------------------------------------

def test_corrupt_file_rejected(client):
    r = _convert(client, "corrupt.bin", "png")
    assert r.status_code in (400, 415, 422), r.text


def test_empty_file_rejected(client):
    r = _convert(client, "empty.txt", "png")
    assert r.status_code in (400, 415, 422), r.text


def test_unsupported_pair_rejected(client):
    r = _convert(client, "sample.jpg", "mp4")
    assert r.status_code in (400, 415, 422), r.text


def test_oversized_file_rejected(client):
    big = b"A" * (26 * 1024 * 1024)  # 26 MB > default MAX_FILE_MB=25
    r = client.post(
        "/api/v1/conversions",
        files={"file": ("big.jpg", io.BytesIO(big), "image/jpeg")},
        data={"target_format": "png"},
    )
    assert r.status_code in (400, 413, 422), r.text


# --- Office -> PDF (LibreOffice, enabled 2026-12-08) --------------------

@pytest.mark.parametrize(
    "filename", ["sample.docx", "sample.xlsx", "sample.pptx"]
)
def test_office_to_pdf_returns_real_pdf(client, filename):
    r = _convert(client, filename, "pdf")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:5] == b"%PDF-"
    assert len(dl.content) > 1000


# --- job lifecycle: get, download, delete ------------------------------

def test_get_conversion_and_download_then_delete(client):
    r = _convert(client, "sample.jpg", "png")
    assert r.status_code in (200, 201), r.text
    jid = _job_id(r)
    assert jid

    got = client.get(f"/api/v1/conversions/{jid}")
    assert got.status_code == 200
    assert got.json().get("status") in ("done", "completed", "success")

    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:8] == PNG_MAGIC

    deleted = client.delete(f"/api/v1/conversions/{jid}")
    assert deleted.status_code in (200, 204), deleted.text

    gone = client.get(_download_url(r))
    assert gone.status_code == 404


def test_upload_then_download_original(client):
    with open(fixture_path("sample.jpg"), "rb") as f:
        r = client.post(
            "/api/v1/files/upload",
            files={"file": ("sample.jpg", f, "image/jpeg")},
        )
    assert r.status_code in (200, 201), r.text
    fid = r.json().get("id") or r.json().get("file_id")
    assert fid
    dl = client.get(f"/api/v1/files/{fid}/download")
    assert dl.status_code == 200
    assert dl.content[:3] == JPG_MAGIC


def test_unknown_job_returns_404(client):
    assert client.get("/api/v1/conversions/does-not-exist").status_code == 404


# --- PDF tools ----------------------------------------------------------

def _pdf_tool(client, path, files_field="file", **data):
    with open(fixture_path("sample.pdf"), "rb") as f:
        return client.post(
            path,
            files={files_field: ("sample.pdf", f, "application/pdf")},
            data=data,
        )


def test_pdf_merge_two_files(client):
    with open(fixture_path("sample.pdf"), "rb") as f1, open(
        fixture_path("sample.pdf"), "rb"
    ) as f2:
        r = client.post(
            "/api/v1/pdf/merge",
            files=[
                ("files", ("a.pdf", f1, "application/pdf")),
                ("files", ("b.pdf", f2, "application/pdf")),
            ],
        )
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC


def test_pdf_rotate(client):
    r = _pdf_tool(client, "/api/v1/pdf/rotate", angle="90")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC


def test_pdf_compress(client):
    r = _pdf_tool(client, "/api/v1/pdf/compress")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC


def test_pdf_split_single_page(client):
    r = _pdf_tool(client, "/api/v1/pdf/split", pages="1")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC


def test_pdf_ocr_returns_searchable_pdf(client):
    r = _pdf_tool(client, "/api/v1/pdf/ocr")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(dl.content)).pages)
    assert "BluuConvert" in text


# --- Image tools ---------------------------------------------------------

def _image_tool(client, path, filename="sample.jpg", **data):
    with open(fixture_path(filename), "rb") as f:
        return client.post(
            path,
            files={"file": (filename, f, "image/jpeg")},
            data=data,
        )


def test_images_convert_endpoint(client):
    r = _image_tool(client, "/api/v1/images/convert", target_format="png")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:8] == PNG_MAGIC


def test_images_resize(client):
    r = _image_tool(client, "/api/v1/images/resize", width="100", height="100")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:3] == JPG_MAGIC


def test_images_compress(client):
    r = _image_tool(client, "/api/v1/images/compress", quality="50")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:3] == JPG_MAGIC


def test_retry_completed_job(client):
    r = _convert(client, "sample.jpg", "png")
    assert r.status_code in (200, 201), r.text
    jid = _job_id(r)
    retry = client.post(f"/api/v1/conversions/{jid}/retry")
    assert retry.status_code in (200, 201), retry.text
    assert retry.json().get("status") in ("done", "completed", "success")
