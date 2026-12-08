"""Shared Pillow safety limits (decompression-bomb protection).

Pillow's default ``Image.MAX_IMAGE_PIXELS`` warns (rather than
rejects) at ~89 MP, and a crafted header can make ``Image.open`` /
``load`` allocate gigabytes before any pixel is read. Every adapter
that opens a user-supplied image imports this module, which sets a
hard 50 MP bound at import time and provides a dimension check to run
on the header (``Image.open``) *before* ``load()`` decodes pixels.

Limits (see docs/security.md):
- 50 MP total pixels, 8192 px per side: opening anything larger is a
  422 ConversionError, never a 500.
"""

from __future__ import annotations

from PIL import Image

from conversion_types.types import ConversionError

MAX_IMAGE_PIXELS = 50_000_000  # ~50 MP total
MAX_IMAGE_SIDE_PX = 8192  # per side

# Hard bound: Pillow raises DecompressionBombError instead of warning.
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


def check_image_dimensions(img: Image.Image) -> None:
    """Reject an opened image whose header declares bomb-like size.

    Call after ``Image.open`` and before ``img.load()`` — the header
    is parsed by ``open``, so this rejects without decoding pixels.
    Raises ConversionError (mapped to HTTP 422 by the routers).
    """
    width, height = img.size
    if (
        width > MAX_IMAGE_SIDE_PX
        or height > MAX_IMAGE_SIDE_PX
        or width * height > MAX_IMAGE_PIXELS
    ):
        raise ConversionError(
            f"image is {width}x{height} px, over the "
            f"{MAX_IMAGE_SIDE_PX} px per side / {MAX_IMAGE_PIXELS // 1_000_000} MP limit"
        )
