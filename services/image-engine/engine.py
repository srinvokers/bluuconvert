"""Image engine facade: re-exports the image_adapter operations (Pillow)."""

from conversion_router.adapters import image_adapter as _img

convert = _img.convert
resize = _img.resize
compress = _img.compress
can_handle = _img.can_handle

ENGINE = "image"
BACKENDS = {"raster": "Pillow"}
