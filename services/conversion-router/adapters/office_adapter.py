"""Office documents.

Real: DOCX -> TXT (python-docx paragraph extraction).
NOT available in this phase: DOCX/XLSX/PPTX -> PDF. That needs a headless
office suite. LibreOffice happens to be installed on this VM, but
converting with it means running a subprocess on user-supplied files,
which the Phase 1 security policy forbids, and Docker/Gotenberg are not
available. So these pairs return a clean 501 — never a fake PDF.
"""

from __future__ import annotations

from pathlib import Path

from conversion_types.types import ConversionError, ConversionNotSupported, ConversionOptions

OFFICE_TO_PDF = {
    ("docx", "pdf"),
    ("xlsx", "pdf"),
    ("pptx", "pdf"),
}

OFFICE_PDF_MESSAGE = (
    "Office to PDF conversion requires LibreOffice/Gotenberg via Docker, "
    "which is not available in this deployment. Subprocess conversion of "
    "uploaded files is disabled by policy in this phase."
)


def can_handle(source: str, target: str) -> bool:
    return (source, target) in OFFICE_TO_PDF or (source, target) == ("docx", "txt")


def convert(input_path: str | Path, output_path: str | Path, options: ConversionOptions) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    target = output_path.suffix.lstrip(".").lower()
    if target == "pdf":
        raise ConversionNotSupported(OFFICE_PDF_MESSAGE)
    if target == "txt":
        from docx import Document

        try:
            doc = Document(str(input_path))
        except Exception as exc:
            raise ConversionError(f"could not read DOCX: {exc}") from exc
        text = "\n".join(p.text for p in doc.paragraphs)
        output_path.write_text(text, encoding="utf-8")
        return {"warning": None, "extra": {"chars": len(text)}}
    raise ConversionError(f"unsupported Office target: {target}")
