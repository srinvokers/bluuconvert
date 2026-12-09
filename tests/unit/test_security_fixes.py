"""Unit tests for the Phase 5 security fixes.

Adapter-level checks (no HTTP): resize bounds, Pillow bomb
protection, page-spec parsing, text sniffing, basename handling,
Office timeout parsing, and the expired-rows purge.
"""
import os
import sqlite3

import pytest

from conftest import fixture_path, png_with_dimensions
from packages.shared.loader import ensure_services_loaded

ensure_services_loaded()

from conversion_router.adapters import image_adapter, office_adapter, pdf_adapter  # noqa: E402
from conversion_types.types import ConversionError, ConversionOptions  # noqa: E402
from packages.shared.magic import _is_text  # noqa: E402
from packages.shared.storage import safe_basename  # noqa: E402

from apps.api.services import db  # noqa: E402


# --- C1: resize bounds (adapter) ----------------------------------------

def test_resize_rejects_huge_dimensions(tmp_path):
    out = tmp_path / "out.png"
    with pytest.raises(ConversionError):
        image_adapter.resize(fixture_path("sample.png"), out, 100000, 100000)


def test_resize_rejects_negative_and_zero_dimensions(tmp_path):
    out = tmp_path / "out.png"
    for width, height in ((-5, 100), (100, -1), (0, 100), (100, 0)):
        with pytest.raises(ConversionError):
            image_adapter.resize(fixture_path("sample.png"), out, width, height)


def test_resize_computed_side_over_limit_rejected(tmp_path):
    # 10000 px wide requested on a square image: the computed height
    # is over the limit too, even though only width was given.
    out = tmp_path / "out.png"
    with pytest.raises(ConversionError):
        image_adapter.resize(fixture_path("sample.png"), out, 10000, None)


def test_resize_small_dimensions_still_work(tmp_path):
    out = tmp_path / "out.png"
    result = image_adapter.resize(fixture_path("sample.png"), out, 100, 100)
    assert out.is_file()
    assert result["extra"]["size"] == (100, 100)


# --- H1: Pillow bomb protection -----------------------------------------

def test_oversized_image_header_rejected_before_load(tmp_path):
    # 9000x100: under 50 MP but over the 8192 px per-side limit.
    bomb = tmp_path / "bomb.png"
    bomb.write_bytes(png_with_dimensions(9000, 100))
    with pytest.raises(ConversionError):
        image_adapter.convert(bomb, tmp_path / "out.png", ConversionOptions())


def test_over_50mp_image_rejected(tmp_path):
    # 8000x7000 = 56 MP: Pillow's own bomb check fires at open.
    bomb = tmp_path / "bomb.png"
    bomb.write_bytes(png_with_dimensions(8000, 7000))
    with pytest.raises(ConversionError):
        image_adapter.convert(bomb, tmp_path / "out.png", ConversionOptions())


def test_ocr_rejects_oversized_image_header(tmp_path):
    from conversion_router.adapters import ocr_adapter

    bomb = tmp_path / "bomb.png"
    bomb.write_bytes(png_with_dimensions(9000, 100))
    with pytest.raises(ConversionError):
        ocr_adapter._load_image(bomb)


# --- M1: bad page spec is a 422, not a 500 ------------------------------

def test_parse_pages_bad_value_raises_conversion_error():
    with pytest.raises(ConversionError):
        pdf_adapter.parse_pages("abc", 5)
    with pytest.raises(ConversionError):
        pdf_adapter.parse_pages("1-abc", 5)
    with pytest.raises(ConversionError):
        pdf_adapter.parse_pages("1-", 5)


# --- H4: PDF page caps ---------------------------------------------------

def test_render_pages_cap(tmp_path):
    # 101 pages requested from a 101-page PDF is over the render cap.
    # Build the PDF with pypdf (fast, no rendering involved).
    from pypdf import PdfReader, PdfWriter

    src = PdfReader(fixture_path("sample.pdf"))
    writer = PdfWriter()
    for _ in range(101):
        writer.add_page(src.pages[0])
    big = tmp_path / "big.pdf"
    with open(big, "wb") as fh:
        writer.write(fh)
    with pytest.raises(ConversionError):
        pdf_adapter._render_pages(big, tmp_path / "out.png", "png", ConversionOptions())


def test_text_extraction_cap(tmp_path):
    from pypdf import PdfReader, PdfWriter

    src = PdfReader(fixture_path("sample.pdf"))
    writer = PdfWriter()
    for _ in range(1001):
        writer.add_page(src.pages[0])
    big = tmp_path / "big.pdf"
    with open(big, "wb") as fh:
        writer.write(fh)
    with pytest.raises(ConversionError):
        pdf_adapter.extract_text(big)


# --- M2: text sniffing checks the whole file -----------------------------

def test_is_text_rejects_nul_past_first_4k():
    assert _is_text(b"hello world") is True
    assert _is_text(b"A" * 5000 + b"\x00" + b"B" * 100) is False
    assert _is_text(b"A" * 70000 + b"\x00") is False


# --- L5: backslash normalisation in safe_basename ------------------------

def test_safe_basename_splits_backslash():
    assert safe_basename("..\\windows\\x.exe") == "x.exe"
    assert safe_basename("C:\\Users\\x\\report.pdf") == "report.pdf"


# --- L3: Office timeout env parsing never crashes ------------------------

def test_office_timeout_seconds_bad_env(monkeypatch):
    monkeypatch.setenv("BLUUCONVERT_OFFICE_TIMEOUT", "abc")
    assert office_adapter.office_timeout_seconds() == 120
    monkeypatch.setenv("BLUUCONVERT_OFFICE_TIMEOUT", "")
    assert office_adapter.office_timeout_seconds() == 120
    monkeypatch.setenv("BLUUCONVERT_OFFICE_TIMEOUT", "99999")
    assert office_adapter.office_timeout_seconds() == 600
    monkeypatch.setenv("BLUUCONVERT_OFFICE_TIMEOUT", "1")
    assert office_adapter.office_timeout_seconds() == 5
    monkeypatch.setenv("BLUUCONVERT_OFFICE_TIMEOUT", "30")
    assert office_adapter.office_timeout_seconds() == 30


def test_office_macro_security_profile_written(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    office_adapter._write_macro_security_profile(profile)
    xcu = profile / "user" / "registrymodifications.xcu"
    assert xcu.is_file()
    text = xcu.read_text(encoding="utf-8")
    assert "MacroSecurityLevel" in text
    assert "<value>3</value>" in text


# --- M3: expired DB rows are purged --------------------------------------

def test_purge_expired_rows_deletes_expired_jobs_and_files():
    db.init_db()
    job_id = db.create_job(
        "purge-test-job", "old.pdf", "pdf", "txt", 123
    )["id"]
    db.create_file(
        "purge-test-file", job_id, "/tmp/old.pdf", None, None,
        "application/pdf", 123,
    )
    # Standalone upload row (no job) from >1h ago.
    db.create_file(
        "purge-test-orphan", None, "/tmp/orphan.pdf", None, None,
        "application/pdf", 123,
    )
    conn = sqlite3.connect(db.DB_PATH)
    conn.execute(
        "UPDATE conversion_jobs SET expires_at='2000-01-01T00:00:00+00:00' "
        "WHERE id=?", (job_id,)
    )
    conn.execute(
        "UPDATE conversion_files SET created_at='2000-01-01T00:00:00+00:00' "
        "WHERE id='purge-test-orphan'"
    )
    conn.commit()
    conn.close()

    result = db.purge_expired_rows()
    # Exact counts are not asserted: jobs.db is shared across the
    # suite (and earlier days), so other expired rows may be purged
    # in the same pass. What matters is that our expired rows go.
    assert result["jobs"] >= 1
    assert result["files_for_expired_jobs"] >= 1
    assert result["orphan_files"] >= 1
    assert db.get_job(job_id) is None
    assert db.get_file("purge-test-file") is None
    assert db.get_file("purge-test-orphan") is None


def test_purge_expired_rows_keeps_fresh_jobs():
    db.init_db()
    job = db.create_job("purge-test-fresh", "new.pdf", "pdf", "txt", 123)
    result = db.purge_expired_rows()
    assert db.get_job(job["id"]) is not None
    db.delete_job(job["id"])
