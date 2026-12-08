"""OCR unit tests — real Tesseract via the ocr adapter (no fakes).

Fixtures are generated at test time with Pillow: a large clear-text
image, a 2-page "scanned" PDF (text rendered as images), a blank image
and a corrupt image. Requires Tesseract installed in this VM.
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from packages.shared.loader import ensure_services_loaded

ensure_services_loaded()

from conversion_router.adapters import ocr_adapter  # noqa: E402
from conversion_router.router import route  # noqa: E402
from conversion_types import registry  # noqa: E402
from conversion_types.types import ConversionError, ConversionOptions  # noqa: E402

TEXT = "Hello OpenConvert OCR"
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _font(size: int = 64):
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except OSError:
        return ImageFont.load_default()


def make_text_image(text: str = TEXT, size=(1200, 300)) -> Image.Image:
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 100), text, fill="black", font=_font())
    return img


def make_scanned_pdf() -> bytes:
    page1 = make_text_image(TEXT)
    page2 = make_text_image("OpenConvert Page Two")
    buf = io.BytesIO()
    page1.save(buf, "PDF", save_all=True, append_images=[page2])
    return buf.getvalue()


@pytest.fixture()
def text_png(tmp_path: Path) -> Path:
    p = tmp_path / "text.png"
    make_text_image().save(p)
    return p


@pytest.fixture()
def text_jpg(tmp_path: Path) -> Path:
    p = tmp_path / "text.jpg"
    make_text_image().save(p, "JPEG", quality=95)
    return p


@pytest.fixture()
def scanned_pdf(tmp_path: Path) -> Path:
    p = tmp_path / "scan.pdf"
    p.write_bytes(make_scanned_pdf())
    return p


@pytest.fixture()
def blank_png(tmp_path: Path) -> Path:
    p = tmp_path / "blank.png"
    Image.new("RGB", (400, 200), "white").save(p)
    return p


@pytest.fixture()
def corrupt_png(tmp_path: Path) -> Path:
    p = tmp_path / "corrupt.png"
    p.write_bytes(b"this is not an image at all")
    return p


def test_tesseract_is_available():
    assert ocr_adapter.is_available() is True
    assert ocr_adapter.tesseract_version() == "5.3.4"


def test_registry_ocr_pairs_supported():
    for source, target in (("jpg", "txt"), ("png", "txt"), ("pdf", "txt-ocr")):
        entry = registry.lookup(source, target)
        assert entry is not None
        assert entry["status"] == "supported", entry
        assert (source, target) in registry.SUPPORTED


def test_image_png_to_txt(text_png, tmp_path):
    out = tmp_path / "out.txt"
    result = ocr_adapter.convert(text_png, out, ConversionOptions())
    text = out.read_text(encoding="utf-8")
    assert "OpenConvert" in text
    assert result["extra"]["chars"] == len(text)


def test_image_jpg_to_txt(text_jpg, tmp_path):
    out = tmp_path / "out.txt"
    ocr_adapter.convert(text_jpg, out, ConversionOptions())
    assert "OpenConvert" in out.read_text(encoding="utf-8")


def test_pdf_to_txt_ocr(scanned_pdf, tmp_path):
    out = tmp_path / "out.txt-ocr"
    result = ocr_adapter.convert(scanned_pdf, out, ConversionOptions())
    text = out.read_text(encoding="utf-8")
    assert "OpenConvert" in text
    assert result["extra"]["pages"] == 2


def test_searchable_pdf_is_valid_and_extractable(scanned_pdf, tmp_path):
    from pypdf import PdfReader

    out = tmp_path / "ocr.pdf"
    result = ocr_adapter.ocr_pdf_to_searchable_pdf(scanned_pdf, out)
    raw = out.read_bytes()
    assert raw[:4] == b"%PDF"
    reader = PdfReader(str(out))
    assert len(reader.pages) == 2
    extracted = "\n".join((page.extract_text() or "") for page in reader.pages)
    assert "OpenConvert" in extracted
    assert result["extra"]["pages"] == 2


def test_blank_image_raises_not_fake_text(blank_png, tmp_path):
    with pytest.raises(ConversionError, match="no text"):
        ocr_adapter.convert(blank_png, tmp_path / "out.txt", ConversionOptions())


def test_corrupt_image_raises(corrupt_png, tmp_path):
    with pytest.raises(ConversionError):
        ocr_adapter.convert(corrupt_png, tmp_path / "out.txt", ConversionOptions())


def test_router_image_to_txt(text_png, tmp_path):
    result = route("png", "txt", text_png, tmp_path, "text.png", ConversionOptions())
    assert result.engine == "ocr"
    assert "OpenConvert" in Path(result.output_path).read_text(encoding="utf-8")


def test_router_pdf_to_txt_ocr(scanned_pdf, tmp_path):
    result = route("pdf", "txt-ocr", scanned_pdf, tmp_path, "scan.pdf", ConversionOptions())
    assert result.engine == "ocr"
    assert "OpenConvert" in Path(result.output_path).read_text(encoding="utf-8")
