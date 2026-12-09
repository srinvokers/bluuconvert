"""OCR unit tests — real Tesseract via the ocr adapter (no fakes).

Fixtures are generated at test time with Pillow: a large clear-text
image, a 2-page "scanned" PDF (text rendered as images), a blank image
and a corrupt image. Requires Tesseract installed in this VM.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from packages.shared.loader import ensure_services_loaded

ensure_services_loaded()

from conversion_router.adapters import ocr_adapter  # noqa: E402
from conversion_router.router import route  # noqa: E402
from conversion_types import registry  # noqa: E402
from conversion_types.types import ConversionError, ConversionOptions  # noqa: E402

TEXT = "Hello BluuConvert OCR"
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
    page2 = make_text_image("BluuConvert Page Two")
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
    version = ocr_adapter.tesseract_version()
    # Any real version (5.3.4, 5.5.0, ...) — the exact version depends on
    # the distro's tesseract package, so assert the shape, not the value.
    assert version is not None
    assert re.fullmatch(r"\d+\.\d+(\.\d+)?", version), version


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
    assert "BluuConvert" in text
    assert result["extra"]["chars"] == len(text)


def test_image_jpg_to_txt(text_jpg, tmp_path):
    out = tmp_path / "out.txt"
    ocr_adapter.convert(text_jpg, out, ConversionOptions())
    assert "BluuConvert" in out.read_text(encoding="utf-8")


def test_pdf_to_txt_ocr(scanned_pdf, tmp_path):
    out = tmp_path / "out.txt-ocr"
    result = ocr_adapter.convert(scanned_pdf, out, ConversionOptions())
    text = out.read_text(encoding="utf-8")
    assert "BluuConvert" in text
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
    assert "BluuConvert" in extracted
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
    assert "BluuConvert" in Path(result.output_path).read_text(encoding="utf-8")


def test_router_pdf_to_txt_ocr(scanned_pdf, tmp_path):
    result = route("pdf", "txt-ocr", scanned_pdf, tmp_path, "scan.pdf", ConversionOptions())
    assert result.engine == "ocr"
    assert "BluuConvert" in Path(result.output_path).read_text(encoding="utf-8")


# --- OCR timeout (Phase 4) ------------------------------------------------
# Timeout plumbing is tested with a stubbed pytesseract so no giant/slow
# input is needed; the real-Tesseract end-to-end case above still covers
# the happy path.

def test_ocr_timeout_default_is_60(monkeypatch):
    monkeypatch.delenv("BLUUCONVERT_OCR_TIMEOUT", raising=False)
    assert ocr_adapter.ocr_timeout_seconds() == 60
    assert ocr_adapter.DEFAULT_OCR_TIMEOUT == 60


def test_ocr_timeout_env_override_is_honoured(monkeypatch):
    monkeypatch.setenv("BLUUCONVERT_OCR_TIMEOUT", "30")
    assert ocr_adapter.ocr_timeout_seconds() == 30
    monkeypatch.setenv("BLUUCONVERT_OCR_TIMEOUT", "120")
    assert ocr_adapter.ocr_timeout_seconds() == 120


def test_ocr_timeout_invalid_env_falls_back_to_default(monkeypatch):
    for bad in ("not-a-number", "", "   ", "1e3x"):
        monkeypatch.setenv("BLUUCONVERT_OCR_TIMEOUT", bad)
        assert ocr_adapter.ocr_timeout_seconds() == 60, bad


def test_ocr_timeout_env_is_clamped(monkeypatch):
    monkeypatch.setenv("BLUUCONVERT_OCR_TIMEOUT", "1")
    assert ocr_adapter.ocr_timeout_seconds() == 5
    monkeypatch.setenv("BLUUCONVERT_OCR_TIMEOUT", "0")
    assert ocr_adapter.ocr_timeout_seconds() == 5
    monkeypatch.setenv("BLUUCONVERT_OCR_TIMEOUT", "-10")
    assert ocr_adapter.ocr_timeout_seconds() == 5
    monkeypatch.setenv("BLUUCONVERT_OCR_TIMEOUT", "9999")
    assert ocr_adapter.ocr_timeout_seconds() == 600


def test_ocr_passes_timeout_to_tesseract(monkeypatch, text_png, tmp_path):
    import pytesseract

    seen: dict = {}

    def fake_image_to_string(img, lang=None, timeout=0, **kwargs):
        seen["timeout"] = timeout
        seen["lang"] = lang
        return "Hello BluuConvert OCR"

    monkeypatch.setenv("BLUUCONVERT_OCR_TIMEOUT", "42")
    monkeypatch.setattr(pytesseract, "image_to_string", fake_image_to_string)
    out = tmp_path / "out.txt"
    ocr_adapter.convert(text_png, out, ConversionOptions())
    assert seen["timeout"] == 42
    assert seen["lang"] == "ind+eng"
    assert out.read_text(encoding="utf-8") == "Hello BluuConvert OCR"


def test_image_ocr_timeout_raises_conversion_error(monkeypatch, text_png, tmp_path):
    import pytesseract

    def slow_image_to_string(img, lang=None, timeout=0, **kwargs):
        raise RuntimeError("Tesseract process timeout after 60 seconds")

    monkeypatch.delenv("BLUUCONVERT_OCR_TIMEOUT", raising=False)
    monkeypatch.setattr(pytesseract, "image_to_string", slow_image_to_string)
    with pytest.raises(ConversionError) as excinfo:
        ocr_adapter.convert(text_png, tmp_path / "out.txt", ConversionOptions())
    assert "timed out after 60s" in str(excinfo.value)
    assert "BLUUCONVERT_OCR_TIMEOUT" in str(excinfo.value)
    assert "image" in str(excinfo.value)


def test_pdf_ocr_timeout_raises_conversion_error(monkeypatch, scanned_pdf, tmp_path):
    import pytesseract

    def slow_image_to_string(img, lang=None, timeout=0, **kwargs):
        raise RuntimeError("tesseract timed out")

    monkeypatch.setattr(pytesseract, "image_to_string", slow_image_to_string)
    with pytest.raises(ConversionError) as excinfo:
        ocr_adapter.convert(scanned_pdf, tmp_path / "out.txt-ocr", ConversionOptions())
    assert "timed out" in str(excinfo.value)
    assert "page 1 of 2" in str(excinfo.value)


def test_searchable_pdf_ocr_timeout_raises_conversion_error(monkeypatch, scanned_pdf, tmp_path):
    import pytesseract

    def slow_image_to_data(img, lang=None, output_type=None, timeout=0, **kwargs):
        raise RuntimeError("Tesseract process timeout")

    monkeypatch.setattr(pytesseract, "image_to_data", slow_image_to_data)
    with pytest.raises(ConversionError) as excinfo:
        ocr_adapter.ocr_pdf_to_searchable_pdf(scanned_pdf, tmp_path / "ocr.pdf")
    assert "timed out" in str(excinfo.value)
    assert "BLUUCONVERT_OCR_TIMEOUT" in str(excinfo.value)
    assert "page 1 of 2" in str(excinfo.value)


def test_ocr_timeout_error_is_not_invented_text(monkeypatch, text_png, tmp_path):
    """A timeout must fail the job, never write invented text."""
    import pytesseract

    def slow_image_to_string(img, lang=None, timeout=0, **kwargs):
        raise RuntimeError("timeout waiting for tesseract")

    monkeypatch.setattr(pytesseract, "image_to_string", slow_image_to_string)
    out = tmp_path / "out.txt"
    with pytest.raises(ConversionError):
        ocr_adapter.convert(text_png, out, ConversionOptions())
    assert not out.exists()
