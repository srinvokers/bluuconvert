"""Conversion-router unit tests — against the real router.

``conversion_router`` lives in a hyphenated directory, so it is loaded
via ``packages.shared.loader.ensure_services_loaded`` (the same loader
``apps/api/main.py`` uses).
"""
import os

import pytest

from conftest import fixture_path
from packages.shared.loader import ensure_services_loaded

ensure_services_loaded()

from conversion_router.router import route  # noqa: E402
from conversion_types.types import ConversionError  # noqa: E402

FIXTURE_FOR = {
    "jpg": "sample.jpg",
    "png": "sample.png",
    "pdf": "sample.pdf",
    "csv": "sample.csv",
    "xlsx": "sample.xlsx",
    "docx": "sample.docx",
    "pptx": "sample.pptx",
    "webp": "sample.webp",
}


@pytest.mark.parametrize(
    "src,dst",
    [
        ("jpg", "png"),
        ("png", "jpg"),
        ("jpg", "webp"),
        ("webp", "png"),
        ("jpg", "pdf"),
        ("pdf", "txt"),
        ("csv", "xlsx"),
        ("xlsx", "csv"),
    ],
)
def test_router_converts_supported_pair(src, dst, tmp_path):
    result = route(
        src, dst, fixture_path(FIXTURE_FOR[src]), tmp_path,
        FIXTURE_FOR[src], None,
    )
    assert os.path.isfile(result.output_path)
    assert os.path.getsize(result.output_path) > 0


@pytest.mark.parametrize("src,dst", [("docx", "pdf"), ("xlsx", "pdf"), ("pptx", "pdf")])
def test_router_converts_office_to_pdf_with_libreoffice(src, dst, tmp_path):
    result = route(
        src, dst, fixture_path(FIXTURE_FOR[src]), tmp_path, FIXTURE_FOR[src], None
    )
    assert os.path.isfile(result.output_path)
    assert os.path.getsize(result.output_path) > 0
    with open(result.output_path, "rb") as f:
        assert f.read(5) == b"%PDF-"
    from pypdf import PdfReader

    assert len(PdfReader(result.output_path).pages) >= 1


@pytest.mark.parametrize("src,dst", [("mp3", "wav"), ("exe", "png"), ("jpg", "mp4")])
def test_router_rejects_unsupported_pair(src, dst, tmp_path):
    with pytest.raises(ConversionError):
        route(src, dst, fixture_path("sample.jpg"), tmp_path, "sample.jpg", None)
