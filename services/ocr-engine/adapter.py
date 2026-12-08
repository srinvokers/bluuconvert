"""OCR engine adapter (stub — Tesseract is not installed in this VM).

See conversion_router.adapters.ocr_adapter for the real behaviour:
``is_available()`` is False here and every conversion raises
ConversionNotSupported (HTTP 501). Nothing is faked.
"""

from conversion_router.adapters import ocr_adapter as _ocr

is_available = _ocr.is_available
can_handle = _ocr.can_handle
convert = _ocr.convert

ENGINE = "ocr"
BACKENDS = {"ocr": None}  # tesseract missing
