"""Figure and table discovery for the ingestion pipeline.

Only metadata is collected: page, bbox, nearby caption, and (optionally) a
short LLM/VLM description.  Crops are rendered in memory and never written to
disk.  Nothing in this module may fail ingestion: an optional description error
degrades to an empty description.
"""

from __future__ import annotations

import logging
import re
from typing import Iterable, Optional, Union

import fitz

from ..config import Settings, settings
from ..llm import describe_figure
from .types import FigureInfo

logger = logging.getLogger(__name__)

# Captions look like "Figure 1: ...", "Fig. 2", "Tableau 3", "Table 4.2".
CAPTION_PATTERN = re.compile(
    r"\b(?:figure|fig\.?|tableau|table)\s*(\d+(?:[.\-]\d+)*)\b",
    re.IGNORECASE,
)

# Search this far (in PDF points) above/below an image for its caption.
CAPTION_WINDOW = 100.0

# Images smaller than this fraction of the page are decorations/logos.
MIN_BBOX_AREA_RATIO = 0.005


def _resolve_pages(
    pages: Union[int, Iterable[object], None],
    page_count: int,
) -> list[int]:
    """Normalise ``pages`` to 1-based page numbers.

    Accepts page numbers, :class:`PageContent` objects, or nothing (all pages).
    """
    if pages is None:
        return list(range(1, page_count + 1))
    if isinstance(pages, int):
        pages = [pages]

    numbers: list[int] = []
    for item in pages:
        raw = getattr(item, "page", item)
        try:
            number = int(raw)
        except (TypeError, ValueError):
            continue
        if 1 <= number <= page_count and number not in numbers:
            numbers.append(number)
    return numbers


def _image_candidates(
    page: fitz.Page,
) -> list[tuple[fitz.Rect, str, int, int]]:
    """Return ``(bbox, kind, pixel_width, pixel_height)`` for page images."""
    candidates: list[tuple[fitz.Rect, str, int, int]] = []
    try:
        infos = page.get_image_info()
    except Exception as exc:
        logger.warning(
            "Image inspection failed on page %s: %s",
            getattr(page, "number", "?") + 1,
            exc,
        )
        return candidates

    for info in infos:
        try:
            bbox = fitz.Rect(info["bbox"])
            width = int(info.get("width") or 0)
            height = int(info.get("height") or 0)
        except Exception:
            continue
        candidates.append((bbox, "figure", width, height))
    return candidates


def _table_candidates(
    page: fitz.Page,
) -> list[tuple[fitz.Rect, str, int, int]]:
    """Return table bboxes when this PyMuPDF build supports find_tables()."""
    finder = getattr(page, "find_tables", None)
    if not callable(finder):
        return []
    try:
        found = finder()
        tables = found.tables
    except Exception as exc:
        logger.debug(
            "Table detection unavailable on page %s: %s",
            getattr(page, "number", "?") + 1,
            exc,
        )
        return []

    candidates: list[tuple[fitz.Rect, str, int, int]] = []
    for table in tables:
        try:
            bbox = fitz.Rect(table.bbox)
        except Exception:
            continue
        candidates.append((bbox, "table", 0, 0))
    return candidates


def _caption_blocks(page: fitz.Page) -> list[tuple[fitz.Rect, str]]:
    """Return text blocks (rect, normalised text) usable as captions."""
    try:
        raw_blocks = page.get_text("blocks")
    except Exception:
        return []

    blocks: list[tuple[fitz.Rect, str]] = []
    for block in raw_blocks:
        if len(block) >= 7 and block[6] != 0:  # skip image blocks
            continue
        if len(block) < 5:
            continue
        text = " ".join(str(block[4]).split())
        if text:
            blocks.append((fitz.Rect(block[:4]), text))
    return blocks


def _find_caption(
    bbox: fitz.Rect,
    caption_blocks: list[tuple[fitz.Rect, str]],
) -> str:
    """Return the closest caption within :data:`CAPTION_WINDOW` of ``bbox``."""
    best: Optional[tuple[float, str]] = None
    for block_rect, text in caption_blocks:
        if not CAPTION_PATTERN.search(text):
            continue

        if block_rect.y0 >= bbox.y1:  # below the figure
            gap = block_rect.y0 - bbox.y1
        elif block_rect.y1 <= bbox.y0:  # above the figure
            gap = bbox.y0 - block_rect.y1
        else:  # overlapping vertically: this is beside, not a caption
            continue

        if gap > CAPTION_WINDOW:
            continue
        if best is None or gap < best[0]:
            best = (gap, text)
    return best[1] if best else ""


def _render_png(page: fitz.Page, bbox: fitz.Rect, dpi: int) -> bytes:
    """Render a bbox to PNG bytes in memory (no temp files)."""
    pixmap = page.get_pixmap(clip=fitz.Rect(bbox), dpi=dpi)
    return pixmap.tobytes("png")


def render_figure_crop(
    pdf_path: str,
    page_number: int,
    bbox: tuple[float, float, float, float],
    cfg: Settings = settings,
) -> bytes:
    """Public, in-memory figure crop renderer for callers outside a page loop."""
    with fitz.open(pdf_path) as doc:
        page = doc[page_number - 1]
        return _render_png(page, fitz.Rect(bbox), cfg.figure_dpi)


def extract_figures(
    pdf_path: str,
    pages: Union[int, Iterable[object], None],
    cfg: Settings = settings,
    llm: Optional[object] = None,
) -> list[FigureInfo]:
    """Collect figures and tables from ``pages`` of ``pdf_path``.

    ``pages`` may be page numbers or :class:`PageContent` objects (for example
    ``ExtractionResult.pages``); pass ``None`` to inspect every page.  When
    ``llm`` is supplied each crop is rendered once and described;
    description failures never propagate.
    """
    try:
        doc = fitz.open(str(pdf_path))
    except Exception as exc:
        logger.warning("Figure extraction skipped for %s: %s", pdf_path, exc)
        return []

    figures: list[FigureInfo] = []
    try:
        for page_number in _resolve_pages(pages, doc.page_count):
            try:
                page = doc[page_number - 1]
                page_area = abs(page.rect.width * page.rect.height) or 1.0
                captions = _caption_blocks(page)
                candidates = _image_candidates(page) + _table_candidates(page)

                for bbox, kind, pixel_width, pixel_height in candidates:
                    if bbox.is_empty or bbox.width <= 0 or bbox.height <= 0:
                        continue

                    area_ratio = abs(bbox.width * bbox.height) / page_area
                    if area_ratio < MIN_BBOX_AREA_RATIO:
                        logger.info(
                            "Skipping tiny %s on page %s (%.3f%% of page area)",
                            kind,
                            page_number,
                            area_ratio * 100,
                        )
                        continue
                    if (
                        kind == "figure"
                        and pixel_width > 0
                        and pixel_height > 0
                        and (
                            pixel_width < cfg.figure_min_pixels
                            or pixel_height < cfg.figure_min_pixels
                        )
                    ):
                        logger.info(
                            "Skipping tiny %s on page %s (%dx%d px)",
                            kind,
                            page_number,
                            pixel_width,
                            pixel_height,
                        )
                        continue

                    caption = _find_caption(bbox, captions)
                    description = ""
                    if llm is not None:
                        try:
                            png = _render_png(page, bbox, cfg.figure_dpi)
                            description = describe_figure(llm, png, caption) or ""
                        except Exception as exc:
                            logger.warning(
                                "Figure description failed on page %s: %s",
                                page_number,
                                exc,
                            )
                            description = ""

                    figures.append(
                        FigureInfo(
                            page=page_number,
                            bbox=(bbox.x0, bbox.y0, bbox.x1, bbox.y1),
                            kind=kind,
                            caption=caption,
                            description=description,
                            # Validation/description review happens later in
                            # the pipeline, never during extraction.
                            validated=False,
                            description_validated=False,
                        )
                    )
            except Exception as exc:
                logger.warning(
                    "Figure extraction failed on page %s: %s", page_number, exc
                )
    finally:
        doc.close()

    return figures
