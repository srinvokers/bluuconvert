"""Image conversions via Pillow (real raster work, no subprocess)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image

from conversion_types.types import ConversionError, ConversionOptions

IMAGE_FORMATS = {"jpg", "png", "webp", "gif", "bmp"}
_PILLOW_FORMAT = {"jpg": "JPEG", "png": "PNG", "webp": "WEBP", "gif": "GIF", "bmp": "BMP"}

# Pillow cannot losslessly keep every mode; JPEG/WebP need RGB(A->RGB).
_RGB_TARGETS = {"jpg"}


def can_handle(source: str, target: str) -> bool:
    if source in IMAGE_FORMATS and target in IMAGE_FORMATS:
        return True
    if source in IMAGE_FORMATS and target == "pdf":
        return True
    return False


def _apply_resize(img: Image.Image, options: ConversionOptions) -> Image.Image:
    if options.width or options.height:
        w, h = img.size
        if options.width and options.height:
            new = (options.width, options.height)
        elif options.width:
            new = (options.width, round(h * options.width / w))
        else:
            new = (round(w * options.height / h), options.height)
        img = img.resize(new, Image.LANCZOS)
    return img


def convert(input_path: str | Path, output_path: str | Path, options: ConversionOptions) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    target = output_path.suffix.lstrip(".").lower()
    if target == "jpeg":
        target = "jpg"
    try:
        img = Image.open(input_path)
        img.load()
    except Exception as exc:
        raise ConversionError(f"could not open image: {exc}") from exc
    img = _apply_resize(img, options)
    try:
        if target == "pdf":
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGB")
            img.save(output_path, "PDF", resolution=150.0)
            return {"warning": None, "extra": {"pages": 1, "size": img.size}}
        fmt = _PILLOW_FORMAT[target]
        if target in _RGB_TARGETS and img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGB")
        save_kw: dict = {}
        if options.quality and fmt in ("JPEG", "WEBP"):
            save_kw["quality"] = max(1, min(95, options.quality))
        if fmt == "PNG":
            save_kw["optimize"] = True
        img.save(output_path, fmt, **save_kw)
    except Exception as exc:
        raise ConversionError(f"image conversion failed: {exc}") from exc
    return {"warning": None, "extra": {"size": img.size}}


def resize(input_path: str | Path, output_path: str | Path, width: int | None, height: int | None) -> dict:
    return convert(input_path, output_path, ConversionOptions(width=width, height=height))


def compress(input_path: str | Path, output_path: str | Path, quality: int = 70) -> dict:
    """Re-encode at lower quality. Returns input/output sizes for reporting."""
    in_size = Path(input_path).stat().st_size
    result = convert(input_path, output_path, ConversionOptions(quality=quality))
    out_size = Path(output_path).stat().st_size
    result["extra"] = {
        **result.get("extra", {}),
        "input_bytes": in_size,
        "output_bytes": out_size,
    }
    return result
