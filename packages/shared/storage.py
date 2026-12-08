"""Storage helpers: randomised internal filenames, safe paths.

Uploaded files are NEVER stored under a user-supplied name. The internal
name is ``<uuid4hex>.<ext>`` inside a fixed storage root, which makes path
traversal impossible (no user input ever reaches the filesystem path).
"""

from __future__ import annotations

import uuid
from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def storage_root() -> Path:
    return project_root() / "storage"


def uploads_dir() -> Path:
    d = storage_root() / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def outputs_dir() -> Path:
    d = storage_root() / "outputs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_file_id() -> str:
    return uuid.uuid4().hex


def internal_path(directory: Path, file_id: str, ext: str) -> Path:
    """Build a storage path from a server-generated id and a validated ext."""
    ext = ext.lower().lstrip(".")
    assert file_id.isalnum() and len(file_id) == 32, "file_id must be uuid hex"
    assert ext.isalnum() and len(ext) <= 10, "ext must be a plain extension"
    return directory / f"{file_id}.{ext}"


def safe_basename(filename: str) -> str:
    """Strip directories / traversal from a user-supplied filename for display.

    ``Path.name`` does not split on backslash on POSIX, so normalise
    Windows separators to ``/`` first (``"..\\\\windows\\\\x.exe"``
    becomes ``"x.exe"``).
    """
    return Path(filename.replace("\\", "/")).name.replace("\x00", "")[:255] or "file"
