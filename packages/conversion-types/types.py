"""Shared conversion types: job status, options, results."""

from __future__ import annotations

from dataclasses import dataclass, field

JOB_STATUSES = ("pending", "processing", "completed", "failed")


@dataclass
class ConversionOptions:
    quality: int | None = None      # JPEG/WebP quality 1-95
    width: int | None = None        # resize target width px
    height: int | None = None       # resize target height px
    pages: str | None = None        # e.g. "1-3", "1,2,5", "all"
    dpi: int = 150                  # PDF rasterisation DPI


@dataclass
class ConversionResult:
    output_path: str
    output_filename: str
    mime_type: str
    engine: str
    warning: str | None = None
    extra: dict = field(default_factory=dict)


class ConversionNotSupported(Exception):
    """Pair is known but cannot run in this deployment (HTTP 501)."""


class ConversionError(Exception):
    """Conversion failed on a supported pair (HTTP 422/500)."""
