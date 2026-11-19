"""Tests for text extraction, OCR fallback and section detection."""

from __future__ import annotations

import io

import fitz
import pytest
from PIL import Image, ImageDraw

from app.config import settings
from app.ingestion.extract import extract_pdf

BODY_TEXT = (
    "Retrieval augmented generation combines a search index with a language "
    "model so that answers cite the retrieved passages. "
) * 3

SCANNED_TEXT = "Scanned page content about neural networks and retrieval."


def _add_body(page: fitz.Page, top: float, text: str = BODY_TEXT) -> None:
    page.insert_textbox(
        fitz.Rect(72, top, 523, top + 400),
        text,
        fontsize=11,
        fontname="helv",
    )


def _make_native_pdf(path) -> None:
    """Two pages: a title, section headings, and native body paragraphs."""
    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text(
        (72, 72), "A Study of Retrieval Systems", fontsize=20, fontname="hebo"
    )
    page1.insert_text((72, 120), "1 Introduction", fontsize=14, fontname="hebo")
    _add_body(page1, 150)

    page2 = doc.new_page()
    page2.insert_text((72, 72), "2 Methods", fontsize=14, fontname="hebo")
    page2.insert_text((72, 110), "2.1 Data", fontsize=12, fontname="hebo")
    _add_body(page2, 140)

    doc.save(str(path))
    doc.close()


def _make_mixed_pdf(path) -> None:
    """Page 1 is image-only (scanned), page 2 has a native text layer."""
    image = Image.new("RGB", (900, 300), "white")
    draw = ImageDraw.Draw(image)
    draw.text((40, 120), SCANNED_TEXT, fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_image(fitz.Rect(72, 72, 520, 300), stream=buffer.getvalue())

    page2 = doc.new_page()
    _add_body(page2, 72)

    doc.save(str(path))
    doc.close()


@pytest.fixture()
def native_pdf(tmp_path):
    path = tmp_path / "native.pdf"
    _make_native_pdf(path)
    return path


@pytest.fixture()
def mixed_pdf(tmp_path):
    path = tmp_path / "mixed.pdf"
    _make_mixed_pdf(path)
    return path


def test_native_pdf_extracts_text_and_sections(native_pdf):
    result = extract_pdf(str(native_pdf))

    assert result.page_count == 2
    assert [page.page for page in result.pages] == [1, 2]
    assert result.ocr_pages == []
    assert result.failed_pages == []

    page1, page2 = result.pages
    assert "1 Introduction" in page1.text
    assert "2 Methods" in page2.text

    # Heading blocks are detected from font size/boldness/numbering.
    intro = next(block for block in page1.blocks if block.text.startswith("1"))
    assert intro.section == "1 Introduction"
    assert intro.bold is True
    assert intro.font_size == pytest.approx(14.0)

    # The largest block on page 1 is the body paragraph, which inherits the
    # section that precedes it.
    body1 = max(page1.blocks, key=lambda block: len(block.text))
    assert body1.section == "1 Introduction"

    # "2 Methods" opens a section and "2.1 Data" nests under it; the stack is
    # kept across the page break because 2 Methods replaced 1 Introduction.
    methods = next(block for block in page2.blocks if block.text == "2 Methods")
    assert methods.section == "2 Methods"

    data = next(block for block in page2.blocks if block.text.startswith("2.1"))
    assert data.section == "2 Methods > 2.1 Data"

    body2 = max(page2.blocks, key=lambda block: len(block.text))
    assert body2.section == "2 Methods > 2.1 Data"

    assert all(isinstance(block.section, str) for block in page1.blocks + page2.blocks)


def test_ocr_runs_only_for_scanned_pages(mixed_pdf):
    calls: list[tuple[int, str]] = []

    def fake_ocr(page, langs):
        calls.append((page.number + 1, langs))
        return SCANNED_TEXT

    result = extract_pdf(str(mixed_pdf), ocr_func=fake_ocr)

    assert calls == [(1, settings.ocr_langs)]
    assert result.ocr_pages == [1]
    assert result.failed_pages == []

    scanned, native = result.pages
    assert scanned.is_scanned is True
    assert scanned.ocr_used is True
    assert SCANNED_TEXT in scanned.text
    assert any(block.text == SCANNED_TEXT for block in scanned.blocks)

    assert native.is_scanned is False
    assert native.ocr_used is False
    assert "Retrieval augmented generation" in native.text


def test_ocr_exception_is_tolerated(mixed_pdf):
    def broken_ocr(page, langs):
        raise RuntimeError("tesseract binary not found")

    result = extract_pdf(str(mixed_pdf), ocr_func=broken_ocr)

    assert result.ocr_pages == [1]
    assert result.failed_pages == []
    scanned = result.pages[0]
    assert scanned.is_scanned is True
    assert scanned.ocr_used is False
    assert scanned.text == ""
    assert result.pages[1].ocr_used is False


def test_empty_ocr_result_keeps_page_scanned_but_not_ocr_used(mixed_pdf):
    result = extract_pdf(str(mixed_pdf), ocr_func=lambda page, langs: "")

    scanned = result.pages[0]
    assert result.ocr_pages == [1]
    assert scanned.is_scanned is True
    assert scanned.ocr_used is False
    assert scanned.text == ""
