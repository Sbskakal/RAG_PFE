"""Typed data exchanged between ingestion modules."""

from __future__ import annotations

from dataclasses import dataclass, field

BBox = tuple[float, float, float, float]


@dataclass
class TextBlock:
    page: int
    text: str
    bbox: BBox
    font_size: float = 0.0
    bold: bool = False
    section: str = ""


@dataclass
class PageContent:
    page: int
    text: str
    blocks: list[TextBlock] = field(default_factory=list)
    is_scanned: bool = False
    ocr_used: bool = False


@dataclass
class FigureInfo:
    page: int
    bbox: BBox
    kind: str = "figure"
    caption: str = ""
    description: str = ""
    validated: bool = False
    description_validated: bool = False


@dataclass
class Chunk:
    index: int
    text: str
    page: int
    section: str


@dataclass
class ExtractionResult:
    pages: list[PageContent]
    figures: list[FigureInfo]
    page_count: int = 0
    failed_pages: list[int] = field(default_factory=list)
    ocr_pages: list[int] = field(default_factory=list)
