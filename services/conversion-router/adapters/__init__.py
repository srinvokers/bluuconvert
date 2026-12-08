"""Adapter package: one small module per conversion family.

Every adapter exposes ``can_handle(source, target)`` and
``convert(input_path, output_path, options) -> dict`` where the dict may
carry a ``warning`` (best-effort reconstructions) and ``extra`` metadata.
Adapters only read the input file and write the output file; they never
execute subprocesses and never run uploaded files.
"""

from . import (
    image_adapter,
    office_adapter,
    ocr_adapter,
    pdf_adapter,
    spreadsheet_adapter,
)

ADAPTERS = (
    image_adapter,
    pdf_adapter,
    spreadsheet_adapter,
    office_adapter,
    ocr_adapter,
)

__all__ = [
    "ADAPTERS",
    "image_adapter",
    "pdf_adapter",
    "spreadsheet_adapter",
    "office_adapter",
    "ocr_adapter",
]
