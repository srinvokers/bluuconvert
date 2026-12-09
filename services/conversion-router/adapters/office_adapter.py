"""Office documents.

Real conversions:
- DOCX -> TXT (python-docx paragraph extraction).
- DOCX / XLSX / PPTX -> PDF via headless LibreOffice, enabled by the user
  on 2026-12-08. LibreOffice 24.2.7.2 is installed at /usr/bin/libreoffice
  (verified). In Docker/production the api image bundles LibreOffice,
  so the same path runs there too.

Safety for the subprocess path (see docs/security.md):
- No shell: ``subprocess.run`` with a fixed argument list, ``shell=False``.
- The input filename is never passed through: the file is copied into a
  fresh private temp dir under a server-generated uuid name, and only
  that path is passed to LibreOffice.
- Each conversion gets its own LibreOffice user profile dir, so parallel
  conversions cannot fight over one profile lock.
- Hard timeout (default 120s, env BLUUCONVERT_OFFICE_TIMEOUT), output is
  validated as a real PDF (%PDF magic, at least 1 page via pypdf) before
  it is accepted. A corrupt/empty office file yields a ConversionError,
  never a fake PDF.
- Macros are never executed: headless convert-to-pdf does not run macros,
  and the input is never opened interactively. The per-job profile also
  sets LibreOffice macro security to its highest level (see
  ``_write_macro_security_profile``), so even a document that tried to
  auto-run a macro could not.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from conversion_types.types import ConversionError, ConversionNotSupported, ConversionOptions

logger = logging.getLogger(__name__)

OFFICE_TO_PDF = {
    ("docx", "pdf"),
    ("xlsx", "pdf"),
    ("pptx", "pdf"),
}

# Per-call LibreOffice timeout (seconds). Same clamped-parse pattern as
# ocr_adapter.ocr_timeout_seconds: invalid values fall back to the
# default, out-of-range values are clamped. Never raises — a bad env
# var must not crash import or startup.
DEFAULT_OFFICE_TIMEOUT = 120
MIN_OFFICE_TIMEOUT = 5
MAX_OFFICE_TIMEOUT = 600
OFFICE_TIMEOUT_ENV = "BLUUCONVERT_OFFICE_TIMEOUT"
# Legacy name still honored for existing deployments.
_LEGACY_OFFICE_TIMEOUT_ENV = "OPENCONVERT_OFFICE_TIMEOUT"


def office_timeout_seconds() -> int:
    """LibreOffice conversion timeout in seconds (env override, clamped)."""
    raw = os.environ.get(OFFICE_TIMEOUT_ENV) or os.environ.get(_LEGACY_OFFICE_TIMEOUT_ENV)
    if raw is None or not str(raw).strip():
        return DEFAULT_OFFICE_TIMEOUT
    try:
        value = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return DEFAULT_OFFICE_TIMEOUT
    return max(MIN_OFFICE_TIMEOUT, min(MAX_OFFICE_TIMEOUT, value))


# LibreOffice user-profile snippet: macro security at its highest
# level (3 = "very high": only macros from trusted sources run, and
# this throwaway per-job profile trusts nothing). Written into the
# per-job profile before LibreOffice starts.
MACRO_SECURITY_XCU = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
 <item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
</oor:items>
"""


def _write_macro_security_profile(profile_dir: Path) -> None:
    """Set macro security to highest in a fresh LibreOffice profile."""
    user_dir = profile_dir / "user"
    user_dir.mkdir(parents=True, exist_ok=True)
    (user_dir / "registrymodifications.xcu").write_text(
        MACRO_SECURITY_XCU, encoding="utf-8"
    )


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
            "the api Docker image to enable it."
        )
    if not input_path.is_file() or input_path.stat().st_size == 0:
        raise ConversionError("office file is empty or missing")

    with tempfile.TemporaryDirectory(prefix="bluuconvert-office-") as tmp:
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
        _write_macro_security_profile(profile)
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
        timeout = office_timeout_seconds()
        try:
            proc = subprocess.run(
                cmd,
                shell=False,
                timeout=timeout,
                capture_output=True,
                text=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise ConversionError(
                f"LibreOffice conversion timed out after {timeout}s"
            ) from exc
        except OSError as exc:
            raise ConversionError(f"could not run LibreOffice: {exc}") from exc

        produced = outdir / f"{work_input.stem}.pdf"
        if proc.returncode != 0 or not produced.is_file():
            # LibreOffice stderr can contain temp paths; log it
            # server-side only and return a generic message (M6).
            logger.warning(
                "LibreOffice conversion failed (exit %s): %s",
                proc.returncode,
                (proc.stderr or proc.stdout or "").strip()[-500:],
            )
            raise ConversionError(
                f"LibreOffice conversion failed (exit {proc.returncode})"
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
