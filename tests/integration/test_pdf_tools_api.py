"""Integration tests for the Phase 3 PDF tool endpoints:
watermark, page-numbers, extract-pages, delete-pages, extract-images.

Each success case downloads the real output and checks its magic bytes /
contents; validation cases assert the documented error status codes.
"""
import io
import zipfile

from pypdf import PdfReader

from conftest import fixture_path

PDF_MAGIC = b"%PDF"
ZIP_MAGIC = b"PK\x03\x04"
PNG_MAGIC = bytes.fromhex("89504E470D0A1A0A")


def _post_pdf(client, path, fixture="multipage.pdf", **data):
    with open(fixture_path(fixture), "rb") as f:
        return client.post(
            path,
            files={"file": (fixture, f, "application/pdf")},
            data=data,
        )


def _download(client, resp):
    body = resp.json()
    url = body.get("download_url") or body.get("downloadUrl")
    if url:
        if url.startswith("http"):
            url = "/" + "/".join(url.split("/")[3:])
        return client.get(url)
    jid = body.get("id") or body.get("job_id") or body.get("file_id")
    return client.get(f"/api/v1/files/{jid}/download")


def _pdf_texts(content):
    reader = PdfReader(io.BytesIO(content))
    return [(p.extract_text() or "") for p in reader.pages]


# --- watermark -----------------------------------------------------------

def test_watermark_endpoint(client):
    r = _post_pdf(client, "/api/v1/pdf/watermark", text="CONFIDENTIAL", opacity="0.3")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC
    texts = _pdf_texts(dl.content)
    assert len(texts) == 3
    assert all("CONFIDENTIAL" in t for t in texts)


def test_watermark_empty_text_returns_422(client):
    r = _post_pdf(client, "/api/v1/pdf/watermark", text="")
    assert r.status_code == 422, r.text


def test_watermark_bad_opacity_returns_422(client):
    r = _post_pdf(client, "/api/v1/pdf/watermark", text="Hi", opacity="5")
    assert r.status_code == 422, r.text


# --- page numbers --------------------------------------------------------

def test_page_numbers_endpoint(client):
    r = _post_pdf(client, "/api/v1/pdf/page-numbers", format="Page N of M")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC
    texts = _pdf_texts(dl.content)
    assert "Page 1 of 3" in texts[0]
    assert "Page 3 of 3" in texts[2]


def test_page_numbers_short_format(client):
    r = _post_pdf(client, "/api/v1/pdf/page-numbers", format="N")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.content[:4] == PDF_MAGIC
    assert "Page Two" in _pdf_texts(dl.content)[1]


def test_page_numbers_bad_format_returns_422(client):
    r = _post_pdf(client, "/api/v1/pdf/page-numbers", format="bogus")
    assert r.status_code == 422, r.text


# --- extract pages -------------------------------------------------------

def test_extract_pages_endpoint(client):
    r = _post_pdf(client, "/api/v1/pdf/extract-pages", pages="1,3")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC
    texts = _pdf_texts(dl.content)
    assert len(texts) == 2
    assert "Page One" in texts[0]
    assert "Page Three" in texts[1]


def test_extract_pages_out_of_range_returns_422(client):
    r = _post_pdf(client, "/api/v1/pdf/extract-pages", pages="2-4")
    assert r.status_code == 422, r.text


# --- delete pages --------------------------------------------------------

def test_delete_pages_endpoint(client):
    r = _post_pdf(client, "/api/v1/pdf/delete-pages", pages="2")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC
    texts = _pdf_texts(dl.content)
    assert len(texts) == 2
    assert "Page One" in texts[0]
    assert "Page Three" in texts[1]


def test_delete_all_pages_returns_422(client):
    r = _post_pdf(client, "/api/v1/pdf/delete-pages", pages="1-3")
    assert r.status_code == 422, r.text


def test_delete_pages_out_of_range_returns_422(client):
    r = _post_pdf(client, "/api/v1/pdf/delete-pages", pages="9")
    assert r.status_code == 422, r.text


# --- extract images ------------------------------------------------------

def test_extract_images_endpoint(client):
    r = _post_pdf(client, "/api/v1/pdf/extract-images", fixture="with_image.pdf")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == ZIP_MAGIC
    with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
        names = zf.namelist()
        assert len(names) == 1
        data = zf.read(names[0])
    assert data[:8] == PNG_MAGIC


def test_extract_images_no_images_returns_404(client):
    r = _post_pdf(client, "/api/v1/pdf/extract-images", fixture="sample.pdf")
    assert r.status_code == 404, r.text
    assert "no embedded images" in r.json().get("detail", "").lower()
