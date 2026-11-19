"""Native PDF text extraction with a per-page OCR fallback.

The extractor produces :class:`PageContent` objects whose ``blocks`` carry a
heuristic ``section`` path such as ``"2 Methods > 2.1 Data"``.  Section tracking
is document-wide (the stack survives page breaks) but a failure on one page is
recorded in ``failed_pages`` instead of aborting the document.
"""

from __future__ import annotations

import logging
import re
from typing import Callable, Optional

import fitz

from ..config import Settings, settings
from . import ocr as ocr_module
from .types import BBox, ExtractionResult, PageContent, TextBlock

logger = logging.getLogger(__name__)

# A heading must be close to the largest text on the page, short and either
# bold, noticeably larger than body text, or explicitly numbered.
HEADING_SIZE_RATIO = 0.85
HEADING_MAX_CHARS = 120
HEADING_BODY_SIZE_FACTOR = 1.15

# "1 Introduction", "2.1 Data", "3.2.1 Evaluation." -- a number group followed
# by a word.  Requiring a letter avoids treating sentences such as
# "2020 was a good year" as headings.
_NUMBERED_HEADING_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)*)\.?\s+[A-Za-zÀ-ÖØ-öø-ÿ]"
)

OcrFunc = Callable[[fitz.Page, str], str]


def _span_is_bold(span: dict) -> bool:
    font = str(span.get("font", "")).lower()
    # PyMuPDF flag bit 4 (value 16) means bold; some fonts only say so in name.
    return bool(int(span.get("flags", 0)) & 16) or "bold" in font or "black" in font


def _block_text(block: dict) -> str:
    lines: list[str] = []
    for line in block.get("lines", []):
        text = "".join(str(span.get("text", "")) for span in line.get("spans", []))
        text = text.strip()
        if text:
            lines.append(text)
    return " ".join(lines)


def _block_style(block: dict) -> tuple[float, bool]:
    """Return the block's largest font size and whether it is mostly bold."""
    sizes: list[float] = []
    bold: list[bool] = []
    for line in block.get("lines", []):
        for span in line.get("spans", []):
            if not str(span.get("text", "")).strip():
                continue
            sizes.append(float(span.get("size", 0.0) or 0.0))
            bold.append(_span_is_bold(span))
    if not sizes:
        return 0.0, False
    is_bold = sum(1 for value in bold if value) / len(bold) >= 0.5
    return max(sizes), is_bold


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _number_depth(text: str) -> Optional[int]:
    """Return the nesting depth implied by a leading number, if any."""
    match = _NUMBERED_HEADING_RE.match(text)
    if not match:
        return None
    return match.group(1).count(".") + 1


def _is_heading(
    text: str,
    size: float,
    bold: bool,
    max_size: float,
    body_size: float,
) -> bool:
    if not text or len(text) > HEADING_MAX_CHARS:
        return False
    if _number_depth(text) is not None:
        return True
    size_ok = max_size > 0 and size >= HEADING_SIZE_RATIO * max_size
    larger_than_body = (
        size > body_size + 0.01 and size >= body_size * HEADING_BODY_SIZE_FACTOR
    )
    return size_ok and (bold or larger_than_body)


def _section_path(stack: list[tuple[int, str]]) -> str:
    return " > ".join(text for _, text in stack)


def _apply_heading(
    stack: list[tuple[int, str]],
    text: str,
    depth: Optional[int],
) -> None:
    level = depth if depth is not None else 1
    # A heading closes every open section at the same or a deeper level.
    while stack and stack[-1][0] >= level:
        stack.pop()
    stack.append((level, text))


def _page_block_infos(page: fitz.Page) -> list[tuple[str, BBox, float, bool]]:
    raw = page.get_text("dict")
    infos: list[tuple[str, BBox, float, bool]] = []
    for block in raw.get("blocks", []):
        if block.get("type", 0) != 0:  # 0 == text, 1 == image
            continue
        text = _block_text(block)
        if not text:
            continue
        size, bold = _block_style(block)
        bbox = tuple(float(value) for value in block.get("bbox", (0.0, 0.0, 0.0, 0.0)))
        infos.append((text, bbox, size, bold))
    return infos


def extract_pdf(
    path: str,
    cfg: Settings = settings,
    ocr_func: Optional[OcrFunc] = None,
) -> ExtractionResult:
    """Extract text, sections and OCR fallbacks from a PDF file.

    ``ocr_func`` lets tests (and alternative OCR backends) replace
    :func:`app.ingestion.ocr.ocr_page`; it receives ``(page, langs)``.
    """
    if ocr_func is None:
        ocr_func = ocr_module.ocr_page

    result = ExtractionResult(pages=[], figures=[])
    doc = fitz.open(path)
    try:
        result.page_count = doc.page_count
        section_stack: list[tuple[int, str]] = []

        for page_number in range(1, doc.page_count + 1):
            try:
                page = doc[page_number - 1]
                infos = _page_block_infos(page)
                sizes = [size for _, _, size, _ in infos if size > 0]
                max_size = max(sizes) if sizes else 0.0
                body_size = _median(sizes)

                blocks: list[TextBlock] = []
                for text, bbox, size, bold in infos:
                    if _is_heading(text, size, bold, max_size, body_size):
                        _apply_heading(section_stack, text, _number_depth(text))
                    blocks.append(
                        TextBlock(
                            page=page_number,
                            text=text,
                            bbox=bbox,
                            font_size=size,
                            bold=bold,
                            section=_section_path(section_stack),
                        )
                    )

                page_text = "\n\n".join(block.text for block in blocks).strip()
                alnum_count = sum(1 for char in page_text if char.isalnum())
                is_scanned = alnum_count < cfg.ocr_min_chars
                ocr_used = False

                if is_scanned:
                    # Only low-text pages pay the OCR cost; native pages skip it.
                    result.ocr_pages.append(page_number)
                    ocr_text = ""
                    try:
                        ocr_text = (ocr_func(page, cfg.ocr_langs) or "").strip()
                    except Exception as exc:
                        logger.warning(
                            "OCR failed on page %s: %s", page_number, exc
                        )
                    if ocr_text:
                        page_text = ocr_text
                        ocr_used = True
                        rect = page.rect
                        blocks.append(
                            TextBlock(
                                page=page_number,
                                text=ocr_text,
                                bbox=(rect.x0, rect.y0, rect.x1, rect.y1),
                                font_size=0.0,
                                bold=False,
                                section=_section_path(section_stack),
                            )
                        )

                result.pages.append(
                    PageContent(
                        page=page_number,
                        text=page_text,
                        blocks=blocks,
                        is_scanned=is_scanned,
                        ocr_used=ocr_used,
                    )
                )
            except Exception as exc:
                logger.warning("Failed to extract page %s: %s", page_number, exc)
                result.failed_pages.append(page_number)
                result.pages.append(PageContent(page=page_number, text=""))
    finally:
        doc.close()

    return result
