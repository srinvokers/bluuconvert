"""Regression tests for the CSV -> XLSX latin-1 fallback (M3).

A CSV that is valid UTF-8 for its first rows and then hits a latin-1
byte used to come out with the first rows duplicated: the UTF-8 read
failed mid-file, the fallback re-read the whole file as latin-1, and
the already-appended rows were never cleared.
"""
import pytest
from openpyxl import load_workbook

from packages.shared.loader import ensure_services_loaded

ensure_services_loaded()

from conversion_router.adapters import spreadsheet_adapter  # noqa: E402
from conversion_types.types import ConversionError  # noqa: E402


def _rows_of(path):
    wb = load_workbook(str(path))
    ws = wb.active
    return [[c.value for c in row] for row in ws.iter_rows()]


def test_csv_latin1_fallback_does_not_duplicate_rows(tmp_path):
    src = tmp_path / "mixed.csv"
    # "café" in latin-1: the 0xE9 byte is invalid UTF-8 on its own,
    # so the UTF-8 read fails on the third row, after two rows landed.
    src.write_bytes(b"a,b\n1,2\ncaf\xe9,3\n")
    out = tmp_path / "out.xlsx"
    result = spreadsheet_adapter._csv_to_xlsx(src, out)
    assert result["extra"]["rows"] == 3
    assert _rows_of(out) == [["a", "b"], ["1", "2"], ["café", "3"]]


def test_csv_row_cap(monkeypatch, tmp_path):
    monkeypatch.setattr(spreadsheet_adapter, "MAX_CSV_ROWS", 2)
    src = tmp_path / "big.csv"
    src.write_text("a\nb\nc\nd\n", encoding="utf-8")
    out = tmp_path / "out.xlsx"
    with pytest.raises(ConversionError, match="more than 2 rows"):
        spreadsheet_adapter._csv_to_xlsx(src, out)
