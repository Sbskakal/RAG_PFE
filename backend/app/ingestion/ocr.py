"""OCR support backed by Tesseract.

The Tesseract binary is optional: ``pytesseract`` may be installed while the
binary is missing (a common Windows setup).  Every function here degrades to a
no-op instead of raising so that PDF ingestion still succeeds without OCR.
"""

from __future__ import annotations

import logging
from typing import Optional

import fitz
from PIL import Image

logger = logging.getLogger(__name__)

OCR_DPI = 200

# Cached once per process: probing the binary on every page is wasteful and the
# answer does not change at runtime.
_available: Optional[bool] = None


def ocr_available() -> bool:
    """Return True when pytesseract and the Tesseract binary are usable."""
    global _available
    if _available is None:
        try:
            import pytesseract

            pytesseract.get_tesseract_version()
            _available = True
        except Exception as exc:  # ImportError, TesseractNotFoundError, ...
            logger.warning("OCR is unavailable, scanned pages will be empty: %s", exc)
            _available = False
    return bool(_available)


def ocr_page(page: fitz.Page, langs: str, dpi: int = OCR_DPI) -> str:
    """Render ``page`` at ``dpi`` (default 200) and OCR it with ``langs``.

    Returns an empty string on any failure (missing binary, bad languages,
    corrupt page).  Callers must treat this as best-effort text.
    """
    if not ocr_available():
        return ""

    try:
        import pytesseract

        pixmap = page.get_pixmap(dpi=dpi)
        mode = {1: "L", 3: "RGB", 4: "RGBA"}.get(pixmap.n, "RGB")
        image = Image.frombytes(mode, (pixmap.width, pixmap.height), pixmap.samples)
        if mode == "RGBA":
            image = image.convert("RGB")
        text = pytesseract.image_to_string(image, lang=langs)
        return (text or "").strip()
    except Exception as exc:
        logger.warning(
            "OCR failed on page %s: %s",
            getattr(page, "number", "?"),
            exc,
        )
        return ""
