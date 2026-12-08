"""Integration tests for PDF -> DOCX/XLSX/PPTX/CSV reconstruction quality.

Real fixtures through the FastAPI app (POST /api/v1/conversions):
text must survive, ruled tables must come back as real tables
(DOCX/XLSX), PPTX gets one slide per page titled with the page's
first line, and every reconstruction response carries the
best-effort quality warning. Layout, fonts and embedded images are
NOT preserved — that is out of scope and covered by the warning.
"""
import io

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from conftest import fixture_path
from packages.shared.loader import ensure_services_loaded

ensure_services_loaded()

from conversion_router.adapters.pdf_adapter import BEST_EFFORT_WARNING  # noqa: E402

SAMPLE = "sample.pdf"
MULTIPAGE = "multipage.pdf"
WITH_TABLE = "with_table.pdf"


def _convert(client, fixture, target_format):
    with open(fixture_path(fixture), "rb") as f:
        return client.post(
            "/api/v1/conversions",
            files={"file": (fixture, f, "application/pdf")},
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


def _convert_and_download(client, fixture, target_format):
    r = _convert(client, fixture, target_format)
    assert r.status_code in (200, 201), r.text
    assert r.json().get("warning") == BEST_EFFORT_WARNING, r.json()
    dl = _download(client, r)
    assert dl.status_code == 200, dl.text
    return dl.content


def _docx_paragraphs(content):
    doc = Document(io.BytesIO(content))
    return [p.text for p in doc.paragraphs], doc.tables


def _xlsx_cells(content):
    wb = load_workbook(io.BytesIO(content))
    ws = wb.active
    cells = [
        [c.value for c in row]
        for row in ws.iter_rows()
        if any(c.value is not None for c in row)
    ]
    return ws.title, cells


def _pptx_slide_texts(content):
    prs = Presentation(io.BytesIO(content))
    return [
        [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame]
        for slide in prs.slides
    ]


# --- DOCX ---------------------------------------------------------------

def test_pdf_to_docx_contains_sample_text(client):
    content = _convert_and_download(client, SAMPLE, "docx")
    paragraphs, tables = _docx_paragraphs(content)
    assert "Hello OpenConvert" in paragraphs
    assert "This is a test PDF generated with reportlab." in paragraphs
    assert tables == []


def test_pdf_to_docx_table_fixture_has_real_table(client):
    content = _convert_and_download(client, WITH_TABLE, "docx")
    paragraphs, tables = _docx_paragraphs(content)
    assert len(tables) == 1
    cells = [[c.text for c in row.cells] for row in tables[0].rows]
    assert cells == [
        ["name", "value"],
        ["alpha", "1"],
        ["beta", "2"],
        ["gamma", "3"],
    ]
    # Surrounding text survives, in reading order around the table.
    assert "Sales Report" in paragraphs
    assert "Monthly figures follow." in paragraphs
    assert "End of report." in paragraphs
    assert paragraphs.index("Monthly figures follow.") < paragraphs.index(
        "End of report."
    )
    # Table cell text must not also be duplicated as plain paragraphs.
    assert "alpha 1" not in paragraphs


def test_pdf_to_docx_multipage_keeps_page_headings(client):
    content = _convert_and_download(client, MULTIPAGE, "docx")
    paragraphs, _tables = _docx_paragraphs(content)
    for label in ("Page One", "Page Two", "Page Three"):
        assert label in paragraphs
    assert paragraphs.count("Page 1") == 1
    assert paragraphs.count("Page 2") == 1
    assert paragraphs.count("Page 3") == 1


# --- XLSX ---------------------------------------------------------------

def test_pdf_to_xlsx_table_fixture_has_table_cells(client):
    content = _convert_and_download(client, WITH_TABLE, "xlsx")
    title, cells = _xlsx_cells(content)
    assert title == "Tables"
    flat = [str(v) for row in cells for v in row if v is not None]
    for expected in ("name", "value", "alpha", "1", "beta", "2", "gamma", "3"):
        assert expected in flat
    assert ["name", "value"] in cells
    assert ["alpha", "1"] in cells


def test_pdf_to_xlsx_text_fallback_is_labelled(client):
    content = _convert_and_download(client, SAMPLE, "xlsx")
    title, cells = _xlsx_cells(content)
    assert title == "Text"  # not "Tables": no table was detected
    assert cells[0] == ["Page", "Text"]
    flat = [str(v) for row in cells for v in row if v is not None]
    assert "Hello OpenConvert" in flat
    assert "This is a test PDF generated with reportlab." in flat


# --- PPTX ---------------------------------------------------------------

def test_pdf_to_pptx_one_slide_per_page_with_first_line_title(client):
    content = _convert_and_download(client, MULTIPAGE, "pptx")
    slides = _pptx_slide_texts(content)
    assert len(slides) == 3
    assert slides[0] == ["Page One"]
    assert slides[1] == ["Page Two"]
    assert slides[2] == ["Page Three"]
    # No generic "Page N" header is prepended any more.
    assert all("Page 1" not in t for texts in slides for t in texts)


def test_pdf_to_pptx_sample_uses_first_line_as_title(client):
    content = _convert_and_download(client, SAMPLE, "pptx")
    slides = _pptx_slide_texts(content)
    assert len(slides) == 1
    assert slides[0][0].startswith("Hello OpenConvert")
    assert "This is a test PDF generated with reportlab." in slides[0][0]


# --- CSV ----------------------------------------------------------------

def test_pdf_to_csv_table_fixture_has_table_rows(client):
    content = _convert_and_download(client, WITH_TABLE, "csv")
    text = content.decode("utf-8")
    assert "name,value" in text
    assert "alpha,1" in text
    assert "beta,2" in text
    assert "gamma,3" in text


# --- warning on every reconstruction ------------------------------------

def test_every_reconstruction_carries_warning(client):
    for target in ("docx", "xlsx", "pptx", "csv"):
        r = _convert(client, SAMPLE, target)
        assert r.status_code in (200, 201), r.text
        assert r.json().get("warning") == BEST_EFFORT_WARNING, r.json()
