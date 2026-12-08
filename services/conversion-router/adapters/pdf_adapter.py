"""PDF conversions and manipulation via pypdf / pdfplumber / pypdfium2.

Real capabilities, verified in this VM:
- PDF -> TXT: pypdf text extraction.
- PDF -> PNG/JPG: pypdfium2 raster rendering (genuine rasterisation, not
  a text dump). One page -> one image; several pages -> a ZIP of images.
- PDF -> DOCX/XLSX/PPTX/CSV: best-effort reconstruction from extracted
  text/tables (pdfplumber + python-docx/openpyxl/python-pptx). Layout,
  fonts and embedded images are NOT preserved; every such result carries
  a quality warning in the response.
- Merge / split / rotate / compress: pypdf.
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
            start, end = int(a), int(b)
            if start < 1 or end > total or start > end:
                raise ConversionError(f"page range {part!r} out of bounds (1-{total})")
            out.extend(range(start - 1, end))
        else:
            n = int(part)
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
    texts = []
    for page in reader.pages:
        try:
            texts.append(page.extract_text() or "")
        except Exception:
            texts.append("")
    return texts


def _to_docx(input_path: Path, output_path: Path) -> dict:
    from docx import Document

    doc = Document()
    for i, text in enumerate(_page_texts(input_path)):
        if i:
            doc.add_page_break()
        doc.add_heading(f"Page {i + 1}", level=2)
        for line in text.splitlines():
            doc.add_paragraph(line)
    doc.save(str(output_path))
    return {"warning": BEST_EFFORT_WARNING, "extra": {}}


def _to_xlsx(input_path: Path, output_path: Path) -> dict:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Tables"
    rows_written = 0
    try:
        with pdfplumber.open(str(input_path)) as pdf:
            for pno, page in enumerate(pdf.pages):
                tables = page.extract_tables() or []
                for tno, table in enumerate(tables):
                    if rows_written:
                        ws.append([])
                    ws.append([f"Page {pno + 1} — Table {tno + 1}"])
                    for row in table:
                        ws.append([("" if c is None else str(c)) for c in row])
                        rows_written += 1
    except Exception as exc:
        raise ConversionError(f"table extraction failed: {exc}") from exc
    if rows_written == 0:
        # Fallback: one text line per row so the file is still useful.
        ws.append(["Page", "Text"])
        for i, text in enumerate(_page_texts(input_path)):
            for line in text.splitlines():
                ws.append([i + 1, line])
                rows_written += 1
    wb.save(str(output_path))
    return {"warning": BEST_EFFORT_WARNING, "extra": {"rows": rows_written}}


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
        tf.text = f"Page {i + 1}"
        for para in tf.paragraphs:
            for run in para.runs:
                run.font.size = Pt(18)
        for line in text.splitlines():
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
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return {"warning": None, "extra": {"pages": total, "files": len(input_paths)}}


def split_pdf(input_path: str | Path, output_path: str | Path, pages: str | None) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    reader = _reader(input_path)
    total = len(reader.pages)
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
    wanted = parse_pages(pages, total)
    writer = PdfWriter()
    for i, page in enumerate(reader.pages):
        if i in wanted:
            page = page.rotate(angle)
        writer.add_page(page)
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return {"warning": None, "extra": {"pages_rotated": len(wanted), "angle": angle}}
