"""CSV <-> XLSX via openpyxl (real spreadsheet work)."""

from __future__ import annotations

import csv
from pathlib import Path

from conversion_types.types import ConversionError, ConversionOptions


def can_handle(source: str, target: str) -> bool:
    return (source, target) in {("csv", "xlsx"), ("xlsx", "csv")}


# A 25 MB CSV can be millions of rows held in an openpyxl Workbook in
# memory; cap it so one upload cannot exhaust RAM.
MAX_CSV_ROWS = 200_000


def convert(input_path: str | Path, output_path: str | Path, options: ConversionOptions) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    target = output_path.suffix.lstrip(".").lower()
    if target == "xlsx":
        return _csv_to_xlsx(input_path, output_path)
    if target == "csv":
        return _xlsx_to_csv(input_path, output_path)
    raise ConversionError(f"unsupported spreadsheet target: {target}")


def _csv_to_xlsx(input_path: Path, output_path: Path) -> dict:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    rows = 0

    def _append(row) -> None:
        nonlocal rows
        rows += 1
        if rows > MAX_CSV_ROWS:
            raise ConversionError(f"CSV has more than {MAX_CSV_ROWS} rows")
        ws.append(row)

    try:
        with open(input_path, newline="", encoding="utf-8-sig") as fh:
            for row in csv.reader(fh):
                _append(row)
    except UnicodeDecodeError:
        # The UTF-8 read can fail mid-file, after some rows were already
        # appended. Clear them (and reset the count) before re-reading
        # as latin-1, or the output would contain the first chunk twice.
        ws.delete_rows(1, ws.max_row)
        rows = 0
        with open(input_path, newline="", encoding="latin-1") as fh:
            for row in csv.reader(fh):
                _append(row)
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(f"could not read CSV: {exc}") from exc
    wb.save(str(output_path))
    return {"warning": None, "extra": {"rows": rows}}


def _xlsx_to_csv(input_path: Path, output_path: Path) -> dict:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(str(input_path), read_only=True, data_only=True)
    except Exception as exc:
        raise ConversionError(f"could not read XLSX: {exc}") from exc
    ws = wb.active
    rows = 0
    warning = None
    if len(wb.sheetnames) > 1:
        warning = (
            f"workbook has {len(wb.sheetnames)} sheets; only the first "
            f"({ws.title!r}) was exported to CSV."
        )
    with open(output_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        for row in ws.iter_rows(values_only=True):
            writer.writerow([("" if c is None else c) for c in row])
            rows += 1
    return {"warning": warning, "extra": {"rows": rows, "sheet": ws.title}}
