"""PDF conversions and manipulation via pypdf / pdfplumber / pypdfium2.

Real capabilities, verified against the test suite:
- PDF -> TXT: pypdf text extraction.
- PDF -> PNG/JPG: pypdfium2 raster rendering (genuine rasterisation, not
  a text dump). One page -> one image; several pages -> a ZIP of images.
- PDF -> DOCX/XLSX/PPTX/CSV: best-effort reconstruction from extracted
  text/tables (pdfplumber + python-docx/openpyxl/python-pptx). Layout,
  fonts and embedded images are NOT preserved; every such result carries
  a quality warning in the response.
- Merge / split / rotate / compress: pypdf.
- Watermark / page numbers / extract pages / delete pages / extract
  images: pypdf + reportlab overlays.
"""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

import pdfplumber
from pypdf import PdfReader, PdfWriter

from conversion_types.types import ConversionError, ConversionOptions

BEST_EFFORT_WARNING = (
    "Best-effort reconstruction from extracted text/tables: original "
    "layout, fonts and images are not preserved. Verify the output "
    "before relying on it."
)

# Page caps (H4): rendering a page is expensive (~a full raster at the
# requested DPI), text extraction is cheap. Rendering/OCR paths cap at
# 100 pages; text/manipulation paths cap at 1000. Over the cap is a
# 422 ConversionError, never a silent partial result.
MAX_RENDER_PDF_PAGES = 100
MAX_TEXT_PDF_PAGES = 1000


def _check_page_count(total: int, limit: int, what: str) -> None:
    if total > limit:
        raise ConversionError(
            f"PDF has {total} pages, over the {limit}-page limit for {what}"
        )


def can_handle(source: str, target: str) -> bool:
    return source == "pdf" and target in {
        "txt", "png", "jpg", "docx", "xlsx", "pptx", "csv",
    }


def parse_pages(pages: str | None, total: int) -> list[int]:
    """Parse '1-3', '1,2,5', 'all' (1-based) into 0-based page indexes."""
    if not pages or pages.strip().lower() == "all":
        return list(range(total))
    out: list[int] = []
    for part in pages.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            try:
                start, end = int(a), int(b)
            except ValueError:
                raise ConversionError(f"invalid page range: {part!r}") from None
            if start < 1 or end > total or start > end:
                raise ConversionError(f"page range {part!r} out of bounds (1-{total})")
            out.extend(range(start - 1, end))
        else:
            try:
                n = int(part)
            except ValueError:
                raise ConversionError(f"invalid page number: {part!r}") from None
            if n < 1 or n > total:
                raise ConversionError(f"page {n} out of bounds (1-{total})")
            out.append(n - 1)
    return sorted(set(out))


def _reader(input_path: Path) -> PdfReader:
    try:
        return PdfReader(str(input_path))
    except Exception as exc:
        raise ConversionError(f"could not read PDF: {exc}") from exc


def extract_text(input_path: str | Path) -> str:
    reader = _reader(Path(input_path))
    _check_page_count(len(reader.pages), MAX_TEXT_PDF_PAGES, "text extraction")
    parts = []
    for i, page in enumerate(reader.pages):
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            parts.append("")
    return "\n".join(parts)


def convert(input_path: str | Path, output_path: str | Path, options: ConversionOptions) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    target = output_path.suffix.lstrip(".").lower()
    if target == "jpeg":
        target = "jpg"
    if target == "txt":
        text = extract_text(input_path)
        output_path.write_text(text, encoding="utf-8")
        return {"warning": None, "extra": {"chars": len(text)}}
    if target in ("png", "jpg"):
        return _render_pages(input_path, output_path, target, options)
    if target == "docx":
        return _to_docx(input_path, output_path)
    if target == "xlsx":
        return _to_xlsx(input_path, output_path)
    if target == "pptx":
        return _to_pptx(input_path, output_path)
    if target == "csv":
        return _to_csv(input_path, output_path)
    raise ConversionError(f"unsupported PDF target: {target}")


def _render_pages(input_path: Path, output_path: Path, target: str, options: ConversionOptions) -> dict:
    """Render PDF pages to raster images with pypdfium2 (real rendering)."""
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(str(input_path))
    except Exception as exc:
        raise ConversionError(f"could not open PDF for rendering: {exc}") from exc
    total = len(pdf)
    pages = parse_pages(options.pages, total)
    _check_page_count(len(pages), MAX_RENDER_PDF_PAGES, "rendering")
    scale = max(options.dpi, 1) / 72.0
    fmt = "PNG" if target == "png" else "JPEG"
    if len(pages) == 1:
        page = pdf[pages[0]]
        bitmap = page.render(scale=scale).to_pil()
        if target == "jpg" and bitmap.mode in ("RGBA", "LA", "P"):
            bitmap = bitmap.convert("RGB")
        bitmap.save(output_path, fmt, quality=options.quality or 90)
        return {"warning": None, "extra": {"pages_rendered": 1, "total_pages": total}}
    # Several pages -> ZIP of images, written straight to output_path
    # (the router names it *.zip when result extra["archive"] is True).
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx in pages:
            bitmap = pdf[idx].render(scale=scale).to_pil()
            if target == "jpg" and bitmap.mode in ("RGBA", "LA", "P"):
                bitmap = bitmap.convert("RGB")
            buf = io.BytesIO()
            bitmap.save(buf, fmt, quality=options.quality or 90)
            zf.writestr(f"page-{idx + 1}.{target}", buf.getvalue())
    return {
        "warning": None,
        "extra": {"pages_rendered": len(pages), "total_pages": total, "archive": True},
    }


def _page_texts(input_path: Path) -> list[str]:
    reader = _reader(input_path)
    _check_page_count(len(reader.pages), MAX_TEXT_PDF_PAGES, "text extraction")
    texts = []
    for page in reader.pages:
        try:
            texts.append(page.extract_text() or "")
        except Exception:
            texts.append("")
    return texts


def _docx_page_content(input_path: Path) -> list[list[tuple[str, object]]]:
    """Per page, ordered ("text", line) / ("table", rows) elements.

    Uses pdfplumber: text lines and detected tables are merged in
    top-to-bottom order, so surrounding text stays in reading order
    around each table. Text lines that fall inside a table's bounding
    box are skipped — their content already appears as table cells.
    Returns [] if pdfplumber cannot open the file (caller falls back
    to plain pypdf text lines).
    """
    pages: list[list[tuple[str, object]]] = []
    try:
        with pdfplumber.open(str(input_path)) as pdf:
            for page in pdf.pages:
                items: list[tuple[float, str, object]] = []
                bboxes: list[tuple[float, float, float, float]] = []
                try:
                    tables = page.find_tables()
                except Exception:
                    tables = []
                for table in tables:
                    try:
                        rows = table.extract()
                    except Exception:
                        continue
                    if not rows:
                        continue
                    bboxes.append(table.bbox)
                    items.append((float(table.bbox[1]), "table", rows))
                try:
                    lines = page.extract_text_lines()
                except Exception:
                    lines = []
                for line in lines:
                    text = (line.get("text") or "").strip()
                    if not text:
                        continue
                    top = float(line.get("top", 0))
                    if any(t0 - 1 <= top <= b1 + 1 for (_x0, t0, _x1, b1) in bboxes):
                        continue  # cell text; already in the table
                    items.append((top, "text", text))
                items.sort(key=lambda it: it[0])
                pages.append([(kind, val) for _top, kind, val in items])
        return pages
    except Exception:
        return []


def _to_docx(input_path: Path, output_path: Path) -> dict:
    from docx import Document

    doc = Document()
    texts = _page_texts(input_path)
    page_contents = _docx_page_content(input_path)
    for i in range(max(len(texts), len(page_contents))):
        if i:
            doc.add_page_break()
        doc.add_heading(f"Page {i + 1}", level=2)
        content = page_contents[i] if i < len(page_contents) else []
        if content:
            for kind, value in content:
                if kind == "text":
                    doc.add_paragraph(value)  # type: ignore[arg-type]
                else:
                    rows = value  # type: ignore[assignment]
                    table = doc.add_table(
                        rows=0, cols=max(len(r) for r in rows)
                    )
                    table.style = "Table Grid"
                    for row in rows:
                        cells = table.add_row().cells
                        for j, cell in enumerate(row):
                            cells[j].text = "" if cell is None else str(cell)
        else:
            # No pdfplumber content for this page: plain text fallback.
            for line in (texts[i] if i < len(texts) else "").splitlines():
                doc.add_paragraph(line)
    doc.save(str(output_path))
    return {"warning": BEST_EFFORT_WARNING, "extra": {}}


def _to_xlsx(input_path: Path, output_path: Path) -> dict:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Tables"
    rows_written = 0
    tables_found = 0
    try:
        with pdfplumber.open(str(input_path)) as pdf:
            _check_page_count(len(pdf.pages), MAX_TEXT_PDF_PAGES, "table extraction")
            for pno, page in enumerate(pdf.pages):
                tables = page.extract_tables() or []
                for tno, table in enumerate(tables):
                    tables_found += 1
                    if rows_written:
                        ws.append([])
                    ws.append([f"Page {pno + 1} — Table {tno + 1}"])
                    for row in table:
                        ws.append([("" if c is None else str(c)) for c in row])
                        rows_written += 1
    except Exception as exc:
        raise ConversionError(f"table extraction failed: {exc}") from exc
    if rows_written == 0:
        # Fallback: no tables detected. Label the sheet "Text" (not
        # "Tables") and keep the Page/Text header so the fallback is
        # obvious — one text line per row.
        ws.title = "Text"
        ws.append(["Page", "Text"])
        for i, text in enumerate(_page_texts(input_path)):
            for line in text.splitlines():
                ws.append([i + 1, line])
                rows_written += 1
    wb.save(str(output_path))
    return {"warning": BEST_EFFORT_WARNING, "extra": {"rows": rows_written, "tables": tables_found}}


def _to_pptx(input_path: Path, output_path: Path) -> dict:
    from pptx import Presentation
    from pptx.util import Inches, Pt

    prs = Presentation()
    blank = prs.slide_layouts[6]
    for i, text in enumerate(_page_texts(input_path)):
        slide = prs.slides.add_slide(blank)
        tx = slide.shapes.add_textbox(Inches(0.5), Inches(0.5), Inches(9), Inches(6.5))
        tf = tx.text_frame
        tf.word_wrap = True
        # First non-empty line becomes the slide title; the remaining
        # lines follow as body text. A blank page keeps "Page N" so the
        # slide is never empty.
        lines = text.splitlines()
        title = next((ln.strip() for ln in lines if ln.strip()), None)
        tf.text = title if title else f"Page {i + 1}"
        for para in tf.paragraphs:
            for run in para.runs:
                run.font.size = Pt(18)
        title_used = False
        for line in lines:
            if not title_used and title is not None and line.strip() == title:
                title_used = True
                continue
            p = tf.add_paragraph()
            p.text = line
            for run in p.runs:
                run.font.size = Pt(12)
    prs.save(str(output_path))
    return {"warning": BEST_EFFORT_WARNING, "extra": {}}


def _to_csv(input_path: Path, output_path: Path) -> dict:
    rows_written = 0
    with open(output_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        try:
            with pdfplumber.open(str(input_path)) as pdf:
                _check_page_count(len(pdf.pages), MAX_TEXT_PDF_PAGES, "table extraction")
                for page in pdf.pages:
                    for table in page.extract_tables() or []:
                        for row in table:
                            writer.writerow([("" if c is None else c) for c in row])
                            rows_written += 1
        except Exception as exc:
            raise ConversionError(f"table extraction failed: {exc}") from exc
    if rows_written == 0:
        with open(output_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["text"])
            for text in _page_texts(input_path):
                for line in text.splitlines():
                    writer.writerow([line])
                    rows_written += 1
    return {"warning": BEST_EFFORT_WARNING, "extra": {"rows": rows_written}}


# ---- Manipulation (also used by the /pdf/* endpoints) -----------------------

def merge_pdfs(input_paths: list[str | Path], output_path: str | Path) -> dict:
    writer = PdfWriter()
    total = 0
    for p in input_paths:
        reader = _reader(Path(p))
        for page in reader.pages:
            writer.add_page(page)
            total += 1
            # Check inside the loop: previously the cap was only checked
            # after every page of every file was already in memory.
            _check_page_count(total, MAX_TEXT_PDF_PAGES, "merge")
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return {"warning": None, "extra": {"pages": total, "files": len(input_paths)}}


def split_pdf(input_path: str | Path, output_path: str | Path, pages: str | None) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    reader = _reader(input_path)
    total = len(reader.pages)
    _check_page_count(total, MAX_TEXT_PDF_PAGES, "split")
    wanted = parse_pages(pages, total)
    if pages and pages.strip().lower() == "all":
        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for idx in wanted:
                w = PdfWriter()
                w.add_page(reader.pages[idx])
                buf = io.BytesIO()
                w.write(buf)
                zf.writestr(f"page-{idx + 1}.pdf", buf.getvalue())
        return {"warning": None, "extra": {"pages": total, "archive": True}}
    writer = PdfWriter()
    for idx in wanted:
        writer.add_page(reader.pages[idx])
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return {"warning": None, "extra": {"pages": len(wanted), "total_pages": total}}


def compress_pdf(input_path: str | Path, output_path: str | Path) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    reader = _reader(input_path)
    _check_page_count(len(reader.pages), MAX_TEXT_PDF_PAGES, "compress")
    writer = PdfWriter()
    for page in reader.pages:
        try:
            page.compress_content_streams()
        except Exception:
            pass
        writer.add_page(page)
    with open(output_path, "wb") as fh:
        writer.write(fh)
    in_size = input_path.stat().st_size
    out_size = output_path.stat().st_size
    warning = None
    if out_size >= in_size:
        warning = (
            "pypdf stream compression could not shrink this PDF further "
            "(e.g. already-compressed images); output is a re-saved copy."
        )
    return {
        "warning": warning,
        "extra": {"input_bytes": in_size, "output_bytes": out_size},
    }


def rotate_pdf(input_path: str | Path, output_path: str | Path, angle: int, pages: str | None) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    if angle % 90 != 0:
        raise ConversionError("rotation angle must be a multiple of 90")
    reader = _reader(input_path)
    total = len(reader.pages)
    _check_page_count(total, MAX_TEXT_PDF_PAGES, "rotate")
    wanted = parse_pages(pages, total)
    writer = PdfWriter()
    for i, page in enumerate(reader.pages):
        if i in wanted:
            page = page.rotate(angle)
        writer.add_page(page)
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return {"warning": None, "extra": {"pages_rotated": len(wanted), "angle": angle}}


# ---- New PDF tools (Phase 3) ----------------------------------------------

NO_IMAGES_MESSAGE = "no embedded images found in this PDF"


def _parse_pages_ordered(pages: str, total: int) -> list[int]:
    """Parse '1,3' / '2-4' (1-based) into 0-based indexes, preserving the
    requested order (unlike parse_pages, which sorts and dedupes)."""
    if not pages or not pages.strip():
        raise ConversionError("pages must not be empty")
    out: list[int] = []
    for part in pages.split(","):
        part = part.strip()
        if not part:
            raise ConversionError(f"invalid page selection: {pages!r}")
        if "-" in part:
            bits = part.split("-", 1)
            try:
                start, end = int(bits[0]), int(bits[1])
            except ValueError:
                raise ConversionError(f"invalid page range: {part!r}") from None
            if start < 1 or end > total or start > end:
                raise ConversionError(f"page range {part!r} out of bounds (1-{total})")
            out.extend(range(start - 1, end))
        else:
            try:
                n = int(part)
            except ValueError:
                raise ConversionError(f"invalid page number: {part!r}") from None
            if n < 1 or n > total:
                raise ConversionError(f"page {n} out of bounds (1-{total})")
            out.append(n - 1)
    return out


def _stamp_overlay(width: float, height: float, draw) -> PdfReader:
    """Build a one-page PDF (reportlab) of the given size; ``draw`` is
    called with the canvas to paint the overlay. Returns a PdfReader."""
    from reportlab.pdfgen import canvas as rl_canvas

    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(width, height))
    draw(c, width, height)
    c.showPage()
    c.save()
    buf.seek(0)
    return PdfReader(buf)


def watermark_pdf(
    input_path: str | Path,
    output_path: str | Path,
    text: str,
    opacity: float = 0.3,
    position: str = "diagonal",
) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    if not text or not text.strip():
        raise ConversionError("watermark text must not be empty")
    if len(text) > 200:
        raise ConversionError("watermark text must be at most 200 characters")
    if not 0.1 <= opacity <= 1.0:
        raise ConversionError("watermark opacity must be between 0.1 and 1.0")
    if position not in ("diagonal", "footer"):
        raise ConversionError("watermark position must be 'diagonal' or 'footer'")
    reader = _reader(input_path)
    _check_page_count(len(reader.pages), MAX_TEXT_PDF_PAGES, "watermark")
    writer = PdfWriter()
    for page in reader.pages:
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)

        def _draw(c, w, h, _text=text, _opacity=opacity, _pos=position):
            c.saveState()
            c.setFillGray(0.5)
            try:
                c.setFillAlpha(_opacity)
            except Exception:
                pass
            if _pos == "diagonal":
                c.setFont("Helvetica-Bold", 48)
                c.translate(w / 2, h / 2)
                c.rotate(45)
                c.drawCentredString(0, 0, _text)
            else:
                c.setFont("Helvetica-Bold", 14)
                c.drawCentredString(w / 2, 36, _text)
            c.restoreState()

        overlay = _stamp_overlay(width, height, _draw)
        # pypdf >= 7: merge only after the page is attached to the writer.
        writer.add_page(page)
        writer.pages[-1].merge_page(overlay.pages[0])
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return {
        "warning": None,
        "extra": {"pages": len(reader.pages), "text": text, "position": position},
    }


def stamp_page_numbers(
    input_path: str | Path,
    output_path: str | Path,
    format: str = "Page N of M",
) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    if format not in ("N", "Page N of M"):
        raise ConversionError("page number format must be 'N' or 'Page N of M'")
    reader = _reader(input_path)
    total = len(reader.pages)
    _check_page_count(total, MAX_TEXT_PDF_PAGES, "page numbers")
    writer = PdfWriter()
    for i, page in enumerate(reader.pages):
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        label = str(i + 1) if format == "N" else f"Page {i + 1} of {total}"

        def _draw(c, w, h, _label=label):
            c.saveState()
            c.setFillGray(0.3)
            c.setFont("Helvetica", 10)
            c.drawCentredString(w / 2, 24, _label)
            c.restoreState()

        overlay = _stamp_overlay(width, height, _draw)
        # pypdf >= 7: merge only after the page is attached to the writer.
        writer.add_page(page)
        writer.pages[-1].merge_page(overlay.pages[0])
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return {"warning": None, "extra": {"pages": total, "format": format}}


def extract_pages_pdf(input_path: str | Path, output_path: str | Path, pages: str) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    reader = _reader(input_path)
    total = len(reader.pages)
    _check_page_count(total, MAX_TEXT_PDF_PAGES, "extract pages")
    wanted = _parse_pages_ordered(pages, total)
    writer = PdfWriter()
    for idx in wanted:
        writer.add_page(reader.pages[idx])
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return {"warning": None, "extra": {"pages": len(wanted), "total_pages": total}}


def delete_pages(input_path: str | Path, output_path: str | Path, pages: str) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    reader = _reader(input_path)
    total = len(reader.pages)
    _check_page_count(total, MAX_TEXT_PDF_PAGES, "delete pages")
    doomed = set(_parse_pages_ordered(pages, total))
    if len(doomed) >= total:
        raise ConversionError(
            "cannot delete all pages: at least one page must remain"
        )
    writer = PdfWriter()
    for i, page in enumerate(reader.pages):
        if i not in doomed:
            writer.add_page(page)
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return {
        "warning": None,
        "extra": {"pages": total - len(doomed), "deleted": len(doomed)},
    }


def extract_images(input_path: str | Path, output_path: str | Path) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    reader = _reader(input_path)
    _check_page_count(len(reader.pages), MAX_TEXT_PDF_PAGES, "extract images")
    found: list[tuple[str, bytes]] = []
    for pno, page in enumerate(reader.pages):
        try:
            images = page.images
        except Exception:
            images = []
        for ino, img in enumerate(images):
            try:
                data = img.data
            except Exception:
                continue
            if not data:
                continue
            name = getattr(img, "name", "") or f"image-{pno + 1}-{ino + 1}"
            # Normalise to a safe, unique filename inside the ZIP.
            safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)
            if not safe:
                safe = f"image-{pno + 1}-{ino + 1}"
            found.append((f"page-{pno + 1}-{safe}", data))
    if not found:
        raise ConversionError(NO_IMAGES_MESSAGE)
    seen: set[str] = set()
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in found:
            unique = name
            n = 2
            while unique in seen:
                stem, _, ext = name.rpartition(".")
                unique = f"{stem}-{n}.{ext}" if ext else f"{name}-{n}"
                n += 1
            seen.add(unique)
            zf.writestr(unique, data)
    return {"warning": None, "extra": {"images": len(found)}}
