#!/usr/bin/env python3
"""Generate real test fixtures for BluuConvert.

Run:  PYTHONPATH=$HOME/.local/lib/python3.12/site-packages python3 generate_fixtures.py
(or from the project venv once it has reportlab/pypdf installed)

Every fixture is a real file with the claimed content -- no placeholders.
- sample.pdf is built with reportlab so the text "Hello BluuConvert" is
  real extractable PDF text (not a rasterised image).
- sample.jpg / sample.png are built with Pillow.
- sample.xlsx is built with openpyxl.
"""
import csv
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))


def main() -> None:
    from PIL import Image
    from openpyxl import Workbook
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    # sample.jpg — 200x200 red JPEG
    Image.new("RGB", (200, 200), (255, 0, 0)).save(
        os.path.join(HERE, "sample.jpg"), "JPEG"
    )

    # sample.png — 200x200 blue PNG
    Image.new("RGB", (200, 200), (0, 0, 255)).save(
        os.path.join(HERE, "sample.png"), "PNG"
    )

    # sample.webp — 200x200 green WEBP (Pillow)
    Image.new("RGB", (200, 200), (0, 255, 0)).save(
        os.path.join(HERE, "sample.webp"), "WEBP"
    )

    # sample.pdf — one A4 page, real extractable text "Hello BluuConvert"
    pdf_path = os.path.join(HERE, "sample.pdf")
    c = canvas.Canvas(pdf_path, pagesize=A4)
    c.setFont("Helvetica", 24)
    c.drawString(72, 750, "Hello BluuConvert")
    c.setFont("Helvetica", 12)
    c.drawString(72, 720, "This is a test PDF generated with reportlab.")
    c.showPage()
    c.save()

    # multipage.pdf — 3 A4 pages labelled Page One / Two / Three
    # (used by the PDF page tools: extract-pages, delete-pages, ...)
    multi_path = os.path.join(HERE, "multipage.pdf")
    c = canvas.Canvas(multi_path, pagesize=A4)
    for label in ("Page One", "Page Two", "Page Three"):
        c.setFont("Helvetica", 24)
        c.drawString(72, 750, label)
        c.showPage()
    c.save()

    # with_image.pdf — one A4 page with a real embedded image
    # (a 100x100 red square drawn with Pillow) plus identifying text.
    from io import BytesIO

    from reportlab.lib.utils import ImageReader

    img_buf = BytesIO()
    Image.new("RGB", (100, 100), (255, 0, 0)).save(img_buf, "PNG")
    img_buf.seek(0)
    img_path = os.path.join(HERE, "with_image.pdf")
    c = canvas.Canvas(img_path, pagesize=A4)
    c.setFont("Helvetica", 24)
    c.drawString(72, 750, "PDF with embedded image")
    c.drawImage(ImageReader(img_buf), 72, 550, width=100, height=100)
    c.showPage()
    c.save()

    # with_table.pdf — one A4 page with a real ruled table (detectable
    # by pdfplumber) plus text before and after it, for reconstruction
    # tests (PDF -> DOCX/XLSX/CSV table extraction).
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    table_path = os.path.join(HERE, "with_table.pdf")
    styles = getSampleStyleSheet()
    table_data = [
        ["name", "value"],
        ["alpha", "1"],
        ["beta", "2"],
        ["gamma", "3"],
    ]
    table = Table(table_data, colWidths=[200, 100])
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 1, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ]
        )
    )
    SimpleDocTemplate(table_path, pagesize=A4).build(
        [
            Paragraph("Sales Report", styles["Heading1"]),
            Paragraph("Monthly figures follow.", styles["Normal"]),
            Spacer(1, 12),
            table,
            Spacer(1, 12),
            Paragraph("End of report.", styles["Normal"]),
        ]
    )

    # sample.csv — header + 3 rows
    with open(os.path.join(HERE, "sample.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "value"])
        w.writerow(["alpha", "1"])
        w.writerow(["beta", "2"])
        w.writerow(["gamma", "3"])

    # sample.xlsx — one sheet, header + 3 rows (same data as sample.csv)
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["name", "value"])
    ws.append(["alpha", 1])
    ws.append(["beta", 2])
    ws.append(["gamma", 3])
    wb.save(os.path.join(HERE, "sample.xlsx"))

    # sample.docx — optional: needs python-docx (used by the DOCX->PDF test)
    try:
        from docx import Document

        doc = Document()
        doc.add_heading("Hello BluuConvert", level=1)
        doc.add_paragraph("This is a test DOCX document.")
        doc.save(os.path.join(HERE, "sample.docx"))
    except ImportError:
        print("python-docx not installed; skipping sample.docx")

    # sample.pptx — needs python-pptx (used by the PPTX->PDF test)
    try:
        from pptx import Presentation

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[0])
        slide.shapes.title.text = "Hello BluuConvert"
        slide.placeholders[1].text = "This is a test PPTX presentation."
        prs.save(os.path.join(HERE, "sample.pptx"))
    except ImportError:
        print("python-pptx not installed; skipping sample.pptx")

    # corrupt.bin — 256 random bytes (not a valid image/PDF/spreadsheet)
    random.seed(42)
    with open(os.path.join(HERE, "corrupt.bin"), "wb") as f:
        f.write(bytes(random.randrange(256) for _ in range(256)))

    # empty.txt — 0 bytes
    open(os.path.join(HERE, "empty.txt"), "wb").close()

    for name in sorted(os.listdir(HERE)):
        p = os.path.join(HERE, name)
        if os.path.isfile(p) and name != os.path.basename(__file__):
            print(f"{name}: {os.path.getsize(p)} bytes")


if __name__ == "__main__":
    main()
