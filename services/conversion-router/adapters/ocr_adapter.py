"""OCR adapter — real Tesseract OCR via pytesseract.

* Image (JPG/PNG/WEBP) -> TXT: ``pytesseract.image_to_string`` with
  languages ``ind+eng``.
* Scanned PDF -> TXT (``txt-ocr`` target): each page is rendered with
  pypdfium2 and OCR'd; the page texts are joined into one text file.
* Scanned PDF -> searchable PDF: see :func:`ocr_pdf_to_searchable_pdf`
  (used by ``POST /api/v1/pdf/ocr``). Each page is rendered, OCR'd with
  word boxes, and rebuilt with reportlab: the rendered page image plus
  an invisible text layer (render mode 3) so the output is a valid,
  text-searchable PDF.

Blank/corrupt input raises :class:`ConversionError` — never invented
text. Tesseract missing raises :class:`ConversionNotSupported` (501).

Each Tesseract call is bounded by a per-call timeout (see
:func:`ocr_timeout_seconds`, env ``BLUUCONVERT_OCR_TIMEOUT``, default
60s, clamped to 5..600s). A timed-out call raises :class:`ConversionError`
with a clear message instead of hanging the job.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

from PIL import Image

from conversion_types.types import (
    ConversionError,
    ConversionNotSupported,
    ConversionOptions,
)
from packages.shared.image_limits import check_image_dimensions

OCR_MESSAGE = (
    "OCR requires Tesseract, which is not installed in this deployment. "
    "Install tesseract-ocr (or run the api Docker image, which bundles it) to enable it."
)

LANGS = "ind+eng"
# 300 dpi rendering gives Tesseract clean glyphs for scanned pages.
OCR_DPI = 300

# Rendering + OCR is ~1-2 s/page and each page is a full 300 dpi
# raster; cap it so one PDF cannot monopolise the worker (H4).
MAX_OCR_PDF_PAGES = 100

# Per-call Tesseract timeout (seconds). Overridable with the
# BLUUCONVERT_OCR_TIMEOUT env var; see ocr_timeout_seconds().
DEFAULT_OCR_TIMEOUT = 60
MIN_OCR_TIMEOUT = 5
MAX_OCR_TIMEOUT = 600
OCR_TIMEOUT_ENV = "BLUUCONVERT_OCR_TIMEOUT"
# Legacy name still honored for existing deployments.
_LEGACY_OCR_TIMEOUT_ENV = "OPENCONVERT_OCR_TIMEOUT"


def ocr_timeout_seconds() -> int:
    """Per-call OCR timeout in seconds.

    Reads ``BLUUCONVERT_OCR_TIMEOUT``; invalid, empty or missing values
    fall back to the default (60s) and out-of-range values are clamped
    to 5..600s. Never raises — a bad env var must not crash startup.
    """
    raw = os.environ.get(OCR_TIMEOUT_ENV) or os.environ.get(_LEGACY_OCR_TIMEOUT_ENV)
    if raw is None or not str(raw).strip():
        return DEFAULT_OCR_TIMEOUT
    try:
        value = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return DEFAULT_OCR_TIMEOUT
    return max(MIN_OCR_TIMEOUT, min(MAX_OCR_TIMEOUT, value))


def _is_timeout_error(exc: BaseException) -> bool:
    """True if ``exc`` indicates a Tesseract timeout.

    pytesseract surfaces a timeout as a RuntimeError mentioning it
    (or a subprocess.TimeoutExpired bubbling up); match on either.
    """
    if isinstance(exc, subprocess.TimeoutExpired):
        return True
    msg = str(exc).lower()
    return "timeout" in msg or "timed out" in msg


def _timeout_error(timeout: int, what: str) -> ConversionError:
    return ConversionError(
        f"OCR timed out after {timeout}s on {what} "
        f"(tune {OCR_TIMEOUT_ENV})"
    )


def is_available() -> bool:
    return shutil.which("tesseract") is not None


def tesseract_version() -> str | None:
    """Installed Tesseract version string (e.g. ``"5.3.4"``), or None."""
    exe = shutil.which("tesseract")
    if exe is None:
        return None
    try:
        out = subprocess.run(
            [exe, "--version"], capture_output=True, text=True, timeout=10
        ).stdout
    except Exception:
        return None
    first = (out or "").splitlines()[0] if out else ""
    # First line looks like "tesseract 5.3.4"
    parts = first.strip().split()
    return parts[1] if len(parts) >= 2 else (first.strip() or None)


def can_handle(source: str, target: str) -> bool:
    if source in {"jpg", "png", "webp"} and target == "txt":
        return True
    if source == "pdf" and target == "txt-ocr":
        return True
    return False


def _require_available() -> None:
    if not is_available():
        raise ConversionNotSupported(OCR_MESSAGE)


def _ocr_image_text(img: Image.Image, what: str = "the image") -> str:
    import pytesseract

    timeout = ocr_timeout_seconds()
    try:
        return pytesseract.image_to_string(img, lang=LANGS, timeout=timeout)
    except Exception as exc:
        if _is_timeout_error(exc):
            raise _timeout_error(timeout, what) from exc
        raise ConversionError(f"OCR failed: {exc}") from exc


def _ocr_image_data(img: Image.Image, what: str, timeout: int) -> dict:
    import pytesseract

    try:
        return pytesseract.image_to_data(
            img, lang=LANGS, output_type=pytesseract.Output.DICT, timeout=timeout
        )
    except Exception as exc:
        if _is_timeout_error(exc):
            raise _timeout_error(timeout, what) from exc
        raise ConversionError(f"OCR failed: {exc}") from exc


def _load_image(input_path: Path) -> Image.Image:
    """Open an image for OCR, rejecting bomb-like dimensions first.

    The header is parsed by ``Image.open``; the dimension check runs
    before ``load()`` decodes pixels, and a DecompressionBombError
    becomes a 422 ConversionError, not a 500.
    """
    try:
        img = Image.open(input_path)
        check_image_dimensions(img)
        img.load()
    except ConversionError:
        raise
    except Image.DecompressionBombError as exc:
        raise ConversionError(f"image exceeds the size limit: {exc}") from exc
    except Exception as exc:
        raise ConversionError(f"could not open image for OCR: {exc}") from exc
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    return img


def _require_text(text: str, what: str) -> str:
    if not text.strip():
        raise ConversionError(f"OCR found no text in {what} (blank or unreadable input)")
    return text


def _render_pdf_pages(
    input_path: Path, options: ConversionOptions
) -> Iterator[tuple[int, int, Image.Image]]:
    """Yield ``(page_number, total_pages, PIL image)`` one page at a time.

    Previously this built a list of every rendered page first: a
    100-page PDF at 300 DPI is ~2.5 GB of PIL images held in RAM
    before OCR even started. Streaming keeps at most one rendered
    page in memory — the caller OCRs it, then drops it.
    """
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(str(input_path))
    except Exception as exc:
        raise ConversionError(f"could not open PDF for OCR: {exc}") from exc
    try:
        total = len(pdf)
        if total == 0:
            raise ConversionError("PDF has no pages to OCR")
        if total > MAX_OCR_PDF_PAGES:
            raise ConversionError(
                f"PDF has {total} pages, over the {MAX_OCR_PDF_PAGES}-page "
                "limit for OCR"
            )
        scale = OCR_DPI / 72.0
        for i, page in enumerate(pdf):
            try:
                image = page.render(scale=scale).to_pil()
            except Exception as exc:
                raise ConversionError(f"could not render PDF page for OCR: {exc}") from exc
            yield i + 1, total, image
    finally:
        pdf.close()


def convert(input_path: str | Path, output_path: str | Path, options: ConversionOptions) -> dict:
    _require_available()
    input_path, output_path = Path(input_path), Path(output_path)
    target = output_path.suffix.lstrip(".").lower()
    if target == "jpeg":
        target = "jpg"
    suffix = input_path.suffix.lstrip(".").lower()
    if suffix == "pdf":
        if target != "txt-ocr":
            raise ConversionError(f"unsupported OCR target for PDF: {target}")
        texts = []
        pages = 0
        for page_no, total, image in _render_pdf_pages(input_path, options):
            texts.append(
                _ocr_image_text(image, f"page {page_no} of {total} of the PDF")
            )
            pages = page_no
        text = "\n".join(texts)
        _require_text(text, "the PDF")
        output_path.write_text(text, encoding="utf-8")
        return {"warning": None, "extra": {"pages": pages, "chars": len(text)}}
    # Image -> TXT
    if target != "txt":
        raise ConversionError(f"unsupported OCR target for image: {target}")
    img = _load_image(input_path)
    text = _require_text(_ocr_image_text(img), "the image")
    output_path.write_text(text, encoding="utf-8")
    return {"warning": None, "extra": {"chars": len(text)}}


def ocr_pdf_to_searchable_pdf(
    input_path: str | Path, output_path: str | Path, options: ConversionOptions | None = None
) -> dict:
    """Render a scanned PDF, OCR every page, and build a searchable PDF.

    Each output page is the rendered page image with an invisible text
    layer (reportlab render mode 3) positioned from Tesseract word boxes,
    so the text is extractable with pypdf/pdfplumber while the page
    still looks like the original scan.
    """
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    _require_available()
    options = options or ConversionOptions()
    input_path, output_path = Path(input_path), Path(output_path)
    timeout = ocr_timeout_seconds()
    texts: list[str] = []
    pages = 0
    try:
        c = canvas.Canvas(str(output_path))
        for page_no, total, img in _render_pdf_pages(input_path, options):
            pages = page_no
            width_px, height_px = img.size
            width_pt = width_px * 72.0 / OCR_DPI
            height_pt = height_px * 72.0 / OCR_DPI
            c.setPageSize((width_pt, height_pt))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=90)
            buf.seek(0)
            c.drawImage(ImageReader(buf), 0, 0, width=width_pt, height=height_pt)
            data = _ocr_image_data(
                img, f"page {page_no} of {total} of the PDF", timeout
            )
            text_obj = c.beginText()
            text_obj.setTextRenderMode(3)  # invisible text
            text_obj.setFont("Helvetica", 10)
            page_words: list[str] = []
            n = len(data.get("text", []))
            for i in range(n):
                word = (data["text"][i] or "").strip()
                if not word:
                    continue
                try:
                    conf = float(data["conf"][i])
                except (TypeError, ValueError):
                    conf = -1
                if conf < 0:
                    continue
                left = float(data["left"][i]) * 72.0 / OCR_DPI
                top = float(data["top"][i]) * 72.0 / OCR_DPI
                height = float(data["height"][i]) * 72.0 / OCR_DPI
                font_size = max(height, 4.0)
                text_obj.setFont("Helvetica", font_size)
                # PDF origin is bottom-left; Tesseract origin is top-left.
                text_obj.setTextOrigin(left, height_pt - top - font_size)
                text_obj.textOut(word)
                page_words.append(word)
            c.drawText(text_obj)
            texts.append(" ".join(page_words))
            c.showPage()
        c.save()
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(f"building searchable PDF failed: {exc}") from exc
    full_text = "\n".join(texts)
    _require_text(full_text, "the PDF")
    return {"warning": None, "extra": {"pages": pages, "chars": len(full_text)}}
