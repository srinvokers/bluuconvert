"""OCR API integration tests — real Tesseract through the FastAPI app.

Fixtures are generated at test time with Pillow (no checked-in binary
fixtures): a large clear-text image, a 2-page "scanned" PDF, a blank
image and a corrupt image.
"""
from __future__ import annotations

import io
import re

import pytest
from PIL import Image, ImageDraw, ImageFont

TEXT = "Hello BluuConvert OCR"
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
PDF_MAGIC = b"%PDF"


def _font(size: int = 64):
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except OSError:
        return ImageFont.load_default()


def _text_image_bytes(text: str = TEXT) -> bytes:
    img = Image.new("RGB", (1200, 300), "white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 100), text, fill="black", font=_font())
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _scanned_pdf_bytes() -> bytes:
    page1 = Image.new("RGB", (1200, 300), "white")
    ImageDraw.Draw(page1).text((40, 100), TEXT, fill="black", font=_font())
    page2 = Image.new("RGB", (1200, 300), "white")
    ImageDraw.Draw(page2).text((40, 100), "BluuConvert Page Two", fill="black", font=_font())
    buf = io.BytesIO()
    page1.save(buf, "PDF", save_all=True, append_images=[page2])
    return buf.getvalue()


def _blank_image_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 200), "white").save(buf, "PNG")
    return buf.getvalue()


def _convert(client, content: bytes, filename: str, target_format: str):
    return client.post(
        "/api/v1/conversions",
        files={"file": (filename, io.BytesIO(content), "application/octet-stream")},
        data={"target_format": target_format},
    )


def _download(client, resp):
    body = resp.json()
    url = body.get("download_url") or body.get("downloadUrl")
    if not url:
        jid = body.get("id") or body.get("job_id")
        url = f"/api/v1/files/{jid}/download"
    if url.startswith("http"):
        url = "/" + "/".join(url.split("/")[3:])
    return client.get(url)


def test_health_reports_tesseract_version(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    ocr = r.json()["engines"]["ocr"]
    assert "available" in ocr.lower()
    # Any real version (5.3.4, 5.5.0, ...) — assert the shape, not the value.
    assert re.search(r"\d+\.\d+(\.\d+)?", ocr), ocr


def test_capabilities_lists_ocr_pairs_supported(client):
    r = client.get("/api/v1/capabilities")
    assert r.status_code == 200
    body = r.json()
    supported = [tuple(p) for p in body.get("supported_pairs", [])]
    assert ("jpg", "txt") in supported
    assert ("png", "txt") in supported
    assert ("pdf", "txt-ocr") in supported


def test_image_to_txt_via_conversions(client):
    r = _convert(client, _text_image_bytes(), "text.png", "txt")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert "BluuConvert" in dl.content.decode("utf-8", errors="replace")


def test_pdf_to_txt_ocr_via_conversions(client):
    r = _convert(client, _scanned_pdf_bytes(), "scan.pdf", "txt-ocr")
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert "BluuConvert" in dl.content.decode("utf-8", errors="replace")


def test_pdf_ocr_endpoint_returns_searchable_pdf(client):
    r = client.post(
        "/api/v1/pdf/ocr",
        files={"file": ("scan.pdf", io.BytesIO(_scanned_pdf_bytes()), "application/pdf")},
    )
    assert r.status_code in (200, 201), r.text
    dl = _download(client, r)
    assert dl.status_code == 200
    assert dl.content[:4] == PDF_MAGIC
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(dl.content))
    assert len(reader.pages) == 2
    extracted = "\n".join((page.extract_text() or "") for page in reader.pages)
    assert "BluuConvert" in extracted


def test_blank_image_conversion_fails(client):
    r = _convert(client, _blank_image_bytes(), "blank.png", "txt")
    assert 400 <= r.status_code < 600, r.text
    assert "BluuConvert" not in r.text


def test_corrupt_image_conversion_fails(client):
    r = _convert(client, b"this is not an image at all", "corrupt.png", "txt")
    assert 400 <= r.status_code < 600, r.text
    assert "BluuConvert" not in r.text
