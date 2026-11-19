"""Tests for figure extraction, caption matching and LLM description."""

from __future__ import annotations

import io

import fitz
import pytest
from PIL import Image

from app.ingestion.figures import extract_figures


class FakeFigureLLM:
    name = "fake"

    def complete(self, prompt, image_png=None):
        assert image_png  # the crop must be rendered in memory
        return "A diagram with three boxes."


class ExplodingLLM:
    name = "exploding"

    def complete(self, prompt, image_png=None):
        raise RuntimeError("vision backend is down")


def _png_bytes(width: int, height: int, color: str = "steelblue") -> bytes:
    image = Image.new("RGB", (width, height), color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _make_figure_pdf(path) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(72, 100, 400, 300), stream=_png_bytes(600, 400))
    page.insert_text(
        (72, 330), "Figure 1: System architecture.", fontsize=11, fontname="helv"
    )
    doc.save(str(path))
    doc.close()


def _make_tiny_image_pdf(path) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(72, 72, 76, 76), stream=_png_bytes(10, 10))
    doc.save(str(path))
    doc.close()


@pytest.fixture()
def figure_pdf(tmp_path):
    path = tmp_path / "figures.pdf"
    _make_figure_pdf(path)
    return path


def test_large_image_with_caption_is_extracted(figure_pdf, tmp_path):
    figures = extract_figures(
        str(figure_pdf), pages=[1], llm=FakeFigureLLM()
    )

    assert len(figures) == 1
    figure = figures[0]
    assert figure.page == 1
    assert figure.kind == "figure"
    assert "Figure 1" in figure.caption
    assert "System architecture" in figure.caption
    assert figure.description == "A diagram with three boxes."
    assert figure.validated is False
    assert figure.description_validated is False

    rect = fitz.Rect(figure.bbox)
    assert rect.y0 == pytest.approx(100.0, abs=1.0)
    assert rect.y1 == pytest.approx(300.0, abs=1.0)
    assert rect.width > 250

    # Rendering must stay in memory: only the source PDF exists on disk.
    assert {item.name for item in tmp_path.iterdir()} == {figure_pdf.name}


def test_tiny_image_is_skipped(tmp_path):
    path = tmp_path / "tiny.pdf"
    _make_tiny_image_pdf(path)

    assert extract_figures(str(path), pages=[1], llm=FakeFigureLLM()) == []


def test_llm_failure_keeps_figure_with_empty_description(figure_pdf):
    figures = extract_figures(str(figure_pdf), pages=[1], llm=ExplodingLLM())

    assert len(figures) == 1
    assert figures[0].description == ""
    assert "Figure 1" in figures[0].caption


def test_pages_accept_page_content_objects(figure_pdf):
    class PageLike:
        page = 1

    figures = extract_figures(str(figure_pdf), pages=[PageLike()], llm=None)

    assert len(figures) == 1
    assert figures[0].description == ""
    assert figures[0].page == 1
