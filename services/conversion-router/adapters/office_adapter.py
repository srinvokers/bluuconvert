"""Office documents.

Real conversions:
- DOCX -> TXT (python-docx paragraph extraction).
- DOCX / XLSX / PPTX -> PDF via headless LibreOffice, enabled by the user
  on 2026-12-08. LibreOffice 24.2.7.2 is installed at /usr/bin/libreoffice
  (verified). In Docker/production the same pairs should go through
  Gotenberg; this local path is the fallback when no Gotenberg is running.

Safety for the subprocess path (see docs/security.md):
- No shell: ``subprocess.run`` with a fixed argument list, ``shell=False``.
- The input filename is never passed through: the file is copied into a
  fresh private temp dir under a server-generated uuid name, and only
  that path is passed to LibreOffice.
- Each conversion gets its own LibreOffice user profile dir, so parallel
  conversions cannot fight over one profile lock.
- Hard timeout (default 120s, env OPENCONVERT_OFFICE_TIMEOUT), output is
  validated as a real PDF (%PDF magic, at least 1 page via pypdf) before
  it is accepted. A corrupt/empty office file yields a ConversionError,
  never a fake PDF.
- Macros are never executed: headless convert-to-pdf does not run macros,
  and the input is never opened interactively.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from conversion_types.types import ConversionError, ConversionNotSupported, ConversionOptions

OFFICE_TO_PDF = {
    ("docx", "pdf"),
    ("xlsx", "pdf"),
    ("pptx", "pdf"),
}

OFFICE_TIMEOUT_SECONDS = int(os.environ.get("OPENCONVERT_OFFICE_TIMEOUT", "120"))


def _libreoffice_binary() -> str | None:
    return shutil.which("libreoffice") or shutil.which("soffice")


def can_handle(source: str, target: str) -> bool:
    return (source, target) in OFFICE_TO_PDF or (source, target) == ("docx", "txt")


def _convert_to_pdf_with_libreoffice(input_path: Path, output_path: Path) -> dict:
    binary = _libreoffice_binary()
    if binary is None:
        raise ConversionNotSupported(
            "Office to PDF conversion requires LibreOffice, which is not "
            "installed in this deployment. Install LibreOffice or run "
            "Gotenberg via Docker to enable it."
        )
    if not input_path.is_file() or input_path.stat().st_size == 0:
        raise ConversionError("office file is empty or missing")

    with tempfile.TemporaryDirectory(prefix="openconvert-office-") as tmp:
        tmpdir = Path(tmp)
        # Server-generated name only; the user-supplied filename never
        # reaches the command line.
        safe_name = f"{uuid.uuid4().hex}{input_path.suffix.lower()}"
        work_input = tmpdir / safe_name
        shutil.copyfile(input_path, work_input)
        outdir = tmpdir / "out"
        outdir.mkdir()
        profile = tmpdir / "profile"
        profile.mkdir()
        profile_uri = f"file://{profile}"
        cmd = [
            binary,
            "--headless",
            "--norestore",
            f"-env:UserInstallation={profile_uri}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(outdir),
            str(work_input),
        ]
        try:
            proc = subprocess.run(
                cmd,
                shell=False,
                timeout=OFFICE_TIMEOUT_SECONDS,
                capture_output=True,
                text=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise ConversionError(
                f"LibreOffice conversion timed out after {OFFICE_TIMEOUT_SECONDS}s"
            ) from exc
        except OSError as exc:
            raise ConversionError(f"could not run LibreOffice: {exc}") from exc

        produced = outdir / f"{work_input.stem}.pdf"
        if proc.returncode != 0 or not produced.is_file():
            detail = (proc.stderr or proc.stdout or "").strip()[-500:]
            raise ConversionError(
                f"LibreOffice conversion failed (exit {proc.returncode}): {detail}"
            )
        # Validate the output is a real PDF before accepting it.
        header = produced.read_bytes()[:5]
        if header != b"%PDF-":
            raise ConversionError("LibreOffice produced a file that is not a PDF")
        try:
            from pypdf import PdfReader

            pages = len(PdfReader(str(produced)).pages)
        except Exception as exc:
            raise ConversionError(f"LibreOffice PDF could not be read: {exc}") from exc
        if pages < 1:
            raise ConversionError("LibreOffice produced an empty PDF")
        shutil.copyfile(produced, output_path)
        return {"warning": None, "extra": {"pages": pages, "engine": "libreoffice"}}


def convert(input_path: str | Path, output_path: str | Path, options: ConversionOptions) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    target = output_path.suffix.lstrip(".").lower()
    if target == "pdf":
        return _convert_to_pdf_with_libreoffice(input_path, output_path)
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
