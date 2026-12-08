"""PDF engine facade: re-exports the pdf_adapter operations.

Engines available in this VM: pypdf (manipulation + text), pdfplumber
(tables), pypdfium2 (real raster rendering). No external service needed.
"""

from conversion_router.adapters import pdf_adapter as _pdf

merge_pdfs = _pdf.merge_pdfs
split_pdf = _pdf.split_pdf
compress_pdf = _pdf.compress_pdf
rotate_pdf = _pdf.rotate_pdf
extract_text = _pdf.extract_text
convert = _pdf.convert
can_handle = _pdf.can_handle
parse_pages = _pdf.parse_pages

ENGINE = "pdf"
BACKENDS = {"manipulation": "pypdf", "tables": "pdfplumber", "render": "pypdfium2"}
