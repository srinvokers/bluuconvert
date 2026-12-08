"""Image conversions via Pillow (real raster work, no subprocess)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image

from conversion_types.types import ConversionError, ConversionOptions
from packages.shared.image_limits import (
    MAX_IMAGE_PIXELS,
    check_image_dimensions,
)

IMAGE_FORMATS = {"jpg", "png", "webp", "gif", "bmp"}
_PILLOW_FORMAT = {"jpg": "JPEG", "png": "PNG", "webp": "WEBP", "gif": "GIF", "bmp": "BMP"}

# Resize bounds (C1): a resize target above these is rejected with a
# 422 ConversionError instead of allocating a gigapixel canvas.
MAX_RESIZE_SIDE_PX = 4096
MAX_RESIZE_PIXELS = MAX_IMAGE_PIXELS  # 50 MP total

# Pillow cannot losslessly keep every mode; JPEG/WebP need RGB(A->RGB).
_RGB_TARGETS = {"jpg"}


def can_handle(source: str, target: str) -> bool:
    if source in IMAGE_FORMATS and target in IMAGE_FORMATS:
        return True
    if source in IMAGE_FORMATS and target == "pdf":
        return True
    return False


def _validate_resize_dims(width: int | None, height: int | None,
                           img_size: tuple[int, int]) -> tuple[int, int] | None:
    """Compute and validate a resize target.

    Returns the (width, height) to resize to, or None when no resize
    was requested. Non-positive or over-limit dimensions raise
    ConversionError (HTTP 422) — never allocate the target canvas.
    """
    if not width and not height:
        return None
    if width is not None and width <= 0:
        raise ConversionError(f"resize width must be positive, got {width}")
    if height is not None and height <= 0:
        raise ConversionError(f"resize height must be positive, got {height}")
    w, h = img_size
    if width and height:
        new = (width, height)
    elif width:
        new = (width, round(h * width / w))
    else:
        new = (round(w * height / h), height)
    if new[0] > MAX_RESIZE_SIDE_PX or new[1] > MAX_RESIZE_SIDE_PX:
        raise ConversionError(
            f"resize target {new[0]}x{new[1]} px exceeds the "
            f"{MAX_RESIZE_SIDE_PX} px per-side limit"
        )
    if new[0] * new[1] > MAX_RESIZE_PIXELS:
        raise ConversionError(
            f"resize target {new[0]}x{new[1]} px exceeds the "
            f"{MAX_RESIZE_PIXELS // 1_000_000} MP limit"
        )
    if new[0] < 1 or new[1] < 1:
        raise ConversionError(
            f"resize target {new[0]}x{new[1]} px is not positive"
        )
    return new


def _apply_resize(img: Image.Image, options: ConversionOptions) -> Image.Image:
    new = _validate_resize_dims(options.width, options.height, img.size)
    if new is not None:
        img = img.resize(new, Image.LANCZOS)
    return img


def _open_image(input_path: Path) -> Image.Image:
    """Open + dimension-check an image before decoding its pixels.

    The header is parsed by ``Image.open``; the dimension check then
    rejects bomb-like images without loading pixels, and a
    DecompressionBombError becomes a 422 ConversionError, not a 500.
    """
    try:
        img = Image.open(input_path)
        check_image_dimensions(img)
        img.load()
    except ConversionError:
        raise
    except Image.DecompressionBombError as exc:
        raise ConversionError(f"image exceeds the size limit: {exc}") from exc
    except Exception as exc:
        raise ConversionError(f"could not open image: {exc}") from exc
    return img


def convert(input_path: str | Path, output_path: str | Path, options: ConversionOptions) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    target = output_path.suffix.lstrip(".").lower()
    if target == "jpeg":
        target = "jpg"
    img = _open_image(input_path)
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
