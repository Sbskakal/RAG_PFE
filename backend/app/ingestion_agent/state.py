"""Typed graph state and JSON-friendly dataclass conversions.

LangGraph checkpoints must be serializable, so the state stores plain dicts.
The existing ingestion functions receive dataclasses again at node boundaries.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from ..ingestion.types import Chunk, FigureInfo, PageContent, TextBlock


def merge_dicts(left: dict | None, right: dict | None) -> dict:
    return {**(left or {}), **(right or {})}


def add_lists(left: list | None, right: list | None) -> list:
    return list(left or []) + list(right or [])


class AgenticState(TypedDict, total=False):
    document_id: int
    source_path: str
    validated: dict
    document: dict
    pdf_path: str
    pages: list[dict]
    page_count: int
    ocr_pages: list[int]
    failed_pages: list[int]
    figures: list[dict]
    figure_descriptions: Annotated[list[dict], add_lists]
    ocr_retry_pages: list[int]
    retry_counts: dict[str, int]
    metadata: dict
    metadata_checked: bool
    chunks: list[dict]
    indexed_counts: dict
    status_detail: dict
    timings: Annotated[dict[str, float], merge_dicts]
    node_logs: Annotated[list[dict], add_lists]
    warnings: Annotated[list[str], add_lists]
    errors: Annotated[list[str], add_lists]
    failed: bool
    failed_node: str
    duplicate: bool
    final_status: str


def block_to_dict(block: TextBlock) -> dict:
    return {
        "page": block.page,
        "text": block.text,
        "bbox": list(block.bbox),
        "font_size": block.font_size,
        "bold": block.bold,
        "section": block.section,
    }


def block_from_dict(data: dict) -> TextBlock:
    bbox = data.get("bbox") or [0.0, 0.0, 0.0, 0.0]
    return TextBlock(
        page=int(data.get("page", 0)),
        text=data.get("text", ""),
        bbox=tuple(float(value) for value in bbox[:4]),
        font_size=float(data.get("font_size", 0.0)),
        bold=bool(data.get("bold", False)),
        section=data.get("section", ""),
    )


def page_to_dict(page: PageContent) -> dict:
    return {
        "page": page.page,
        "text": page.text,
        "blocks": [block_to_dict(block) for block in page.blocks],
        "is_scanned": page.is_scanned,
        "ocr_used": page.ocr_used,
    }


def page_from_dict(data: dict) -> PageContent:
    return PageContent(
        page=int(data.get("page", 0)),
        text=data.get("text", ""),
        blocks=[block_from_dict(block) for block in data.get("blocks", [])],
        is_scanned=bool(data.get("is_scanned", False)),
        ocr_used=bool(data.get("ocr_used", False)),
    )


def figure_to_dict(figure: FigureInfo) -> dict:
    return {
        "page": figure.page,
        "bbox": list(figure.bbox),
        "kind": figure.kind,
        "caption": figure.caption,
        "description": figure.description,
        "validated": figure.validated,
        "description_validated": figure.description_validated,
    }


def figure_from_dict(data: dict) -> FigureInfo:
    bbox = data.get("bbox") or [0.0, 0.0, 0.0, 0.0]
    return FigureInfo(
        page=int(data.get("page", 0)),
        bbox=tuple(float(value) for value in bbox[:4]),
        kind=data.get("kind", "figure"),
        caption=data.get("caption", ""),
        description=data.get("description", ""),
        validated=bool(data.get("validated", False)),
        description_validated=bool(data.get("description_validated", False)),
    )


def chunk_to_dict(chunk: Chunk) -> dict:
    return {
        "index": chunk.index,
        "text": chunk.text,
        "page": chunk.page,
        "section": chunk.section,
    }


def chunk_from_dict(data: dict) -> Chunk:
    return Chunk(
        index=int(data.get("index", 0)),
        text=data.get("text", ""),
        page=int(data.get("page", 0)),
        section=data.get("section", ""),
    )
