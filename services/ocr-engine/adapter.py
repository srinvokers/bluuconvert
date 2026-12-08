"""OCR engine adapter.

Thin re-export of the real adapter in
``conversion_router.adapters.ocr_adapter``: Tesseract 5.3.4 is installed
in this VM (verified 2026-12-08, langs eng/ind), so ``is_available()``
is True and conversions work. When Tesseract is absent (e.g. after a VM
restart — apt installs do not persist outside ~), ``convert`` raises
ConversionNotSupported (HTTP 501). Nothing is faked.
"""

from conversion_router.adapters import ocr_adapter as _ocr

is_available = _ocr.is_available
can_handle = _ocr.can_handle
convert = _ocr.convert

ENGINE = "ocr"
BACKENDS = {"ocr": "tesseract"}  # via ocr_adapter; None when tesseract missing
