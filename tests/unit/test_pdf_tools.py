"""Adapter-level tests for the Phase 3 PDF tools: watermark, page numbers,
extract-pages, delete-pages, extract-images.

Run against the real pypdf/reportlab code — no mocks, no fake output.
"""
import io
import zipfile

import pytest
from pypdf import PdfReader

from conftest import fixture_path
from packages.shared.loader import ensure_services_loaded

ensure_services_loaded()

from conversion_router.adapters import pdf_adapter  # noqa: E402
from conversion_types.types import ConversionError  # noqa: E402

MULTIPAGE = fixture_path("multipage.pdf")
WITH_IMAGE = fixture_path("with_image.pdf")
SAMPLE = fixture_path("sample.pdf")

PNG_MAGIC = bytes.fromhex("89504E470D0A1A0A")


def _texts(path):
    reader = PdfReader(str(path))
    return [(p.extract_text() or "") for p in reader.pages]


def _page_count(path):
    return len(PdfReader(str(path)).pages)


# --- watermark ----------------------------------------------------------

def test_watermark_diagonal_stamps_every_page(tmp_path):
    out = tmp_path / "wm.pdf"
    result = pdf_adapter.watermark_pdf(MULTIPAGE, out, "CONFIDENTIAL")
    assert result["extra"]["pages"] == 3
    assert out.read_bytes()[:4] == b"%PDF"
    for text in _texts(out):
        assert "CONFIDENTIAL" in text


def test_watermark_footer_keeps_original_text(tmp_path):
    out = tmp_path / "wm.pdf"
    pdf_adapter.watermark_pdf(MULTIPAGE, out, "DRAFT", position="footer")
    texts = _texts(out)
    assert "Page One" in texts[0]
    assert "DRAFT" in texts[0]


def test_watermark_rejects_empty_text(tmp_path):
    with pytest.raises(ConversionError):
        pdf_adapter.watermark_pdf(MULTIPAGE, tmp_path / "x.pdf", "   ")


def test_watermark_rejects_long_text(tmp_path):
    with pytest.raises(ConversionError):
        pdf_adapter.watermark_pdf(MULTIPAGE, tmp_path / "x.pdf", "x" * 201)


def test_watermark_rejects_bad_opacity(tmp_path):
    with pytest.raises(ConversionError):
        pdf_adapter.watermark_pdf(MULTIPAGE, tmp_path / "x.pdf", "Hi", opacity=0.05)
    with pytest.raises(ConversionError):
        pdf_adapter.watermark_pdf(MULTIPAGE, tmp_path / "x.pdf", "Hi", opacity=1.5)


def test_watermark_rejects_bad_position(tmp_path):
    with pytest.raises(ConversionError):
        pdf_adapter.watermark_pdf(MULTIPAGE, tmp_path / "x.pdf", "Hi", position="top")


# --- page numbers --------------------------------------------------------

def test_page_numbers_long_format(tmp_path):
    out = tmp_path / "num.pdf"
    result = pdf_adapter.stamp_page_numbers(MULTIPAGE, out)
    assert result["extra"]["pages"] == 3
    texts = _texts(out)
    assert "Page 1 of 3" in texts[0]
    assert "Page 2 of 3" in texts[1]
    assert "Page 3 of 3" in texts[2]
    assert "Page One" in texts[0]  # original content preserved


def test_page_numbers_short_format(tmp_path):
    out = tmp_path / "num.pdf"
    pdf_adapter.stamp_page_numbers(MULTIPAGE, out, format="N")
    texts = _texts(out)
    assert "Page Two" in texts[1]
    # The stamped number is its own line on the page.
    assert "\n2\n" in "\n" + texts[1] + "\n" or texts[1].strip().endswith("2")


def test_page_numbers_rejects_bad_format(tmp_path):
    with pytest.raises(ConversionError):
        pdf_adapter.stamp_page_numbers(MULTIPAGE, tmp_path / "x.pdf", format="p. N")


# --- extract pages -------------------------------------------------------

def test_extract_pages_subset(tmp_path):
    out = tmp_path / "ext.pdf"
    result = pdf_adapter.extract_pages_pdf(MULTIPAGE, out, "1,3")
    assert result["extra"]["pages"] == 2
    texts = _texts(out)
    assert len(texts) == 2
    assert "Page One" in texts[0]
    assert "Page Three" in texts[1]


def test_extract_pages_range_and_order(tmp_path):
    out = tmp_path / "ext.pdf"
    pdf_adapter.extract_pages_pdf(MULTIPAGE, out, "3,1")
    texts = _texts(out)
    assert len(texts) == 2
    assert "Page Three" in texts[0]  # requested order preserved
    assert "Page One" in texts[1]


def test_extract_pages_out_of_range(tmp_path):
    with pytest.raises(ConversionError):
        pdf_adapter.extract_pages_pdf(MULTIPAGE, tmp_path / "x.pdf", "2-4")
    with pytest.raises(ConversionError):
        pdf_adapter.extract_pages_pdf(MULTIPAGE, tmp_path / "x.pdf", "0")
    with pytest.raises(ConversionError):
        pdf_adapter.extract_pages_pdf(MULTIPAGE, tmp_path / "x.pdf", "abc")


# --- delete pages --------------------------------------------------------

def test_delete_pages_keeps_rest(tmp_path):
    out = tmp_path / "del.pdf"
    result = pdf_adapter.delete_pages(MULTIPAGE, out, "2")
    assert result["extra"]["pages"] == 2
    assert result["extra"]["deleted"] == 1
    texts = _texts(out)
    assert "Page One" in texts[0]
    assert "Page Three" in texts[1]


def test_delete_pages_rejects_delete_all(tmp_path):
    with pytest.raises(ConversionError):
        pdf_adapter.delete_pages(MULTIPAGE, tmp_path / "x.pdf", "1-3")


def test_delete_pages_out_of_range(tmp_path):
    with pytest.raises(ConversionError):
        pdf_adapter.delete_pages(MULTIPAGE, tmp_path / "x.pdf", "4")


# --- extract images ------------------------------------------------------

def test_extract_images_zip_contents(tmp_path):
    out = tmp_path / "imgs.zip"
    result = pdf_adapter.extract_images(WITH_IMAGE, out)
    assert result["extra"]["images"] == 1
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        assert len(names) == 1
        data = zf.read(names[0])
    assert data[:8] == PNG_MAGIC  # real image bytes, not a placeholder


def test_extract_images_no_images_raises(tmp_path):
    with pytest.raises(ConversionError) as excinfo:
        pdf_adapter.extract_images(SAMPLE, tmp_path / "x.zip")
    assert pdf_adapter.NO_IMAGES_MESSAGE in str(excinfo.value)
