"""Tests for section-aware chunking."""

from __future__ import annotations

from types import SimpleNamespace

from app.ingestion.chunking import chunk_pages, count_tokens
from app.ingestion.types import PageContent, TextBlock


def cfg(tokens: int = 30, ratio: float = 0.2) -> SimpleNamespace:
    return SimpleNamespace(chunk_tokens=tokens, chunk_overlap_ratio=ratio)


def make_page(number: int, entries: list[tuple[str, str]]) -> PageContent:
    """Build a page from ``(section, text)`` block entries."""
    blocks = [
        TextBlock(
            page=number,
            text=text,
            bbox=(0.0, float(index * 10), 400.0, float(index * 10 + 10)),
            section=section,
        )
        for index, (section, text) in enumerate(entries)
    ]
    return PageContent(
        page=number,
        text="\n".join(text for _, text in entries),
        blocks=blocks,
    )


def has_text_overlap(first: str, second: str, minimum: int = 4) -> bool:
    """True when a suffix of ``first`` is a prefix of ``second``."""
    limit = min(len(first), len(second))
    for size in range(limit, minimum - 1, -1):
        if first.endswith(second[:size]):
            return True
    return False


# ---------------------------------------------------------------------------
# Page / section handling
# ---------------------------------------------------------------------------


def test_chunks_span_pages_and_record_the_first_page():
    pages = [
        make_page(1, [("Introduction", "alpha1 beta1 gamma1 delta1 epsilon1")]),
        make_page(2, [("Introduction", "zeta2 eta2 theta2 iota2 kappa2")]),
    ]
    chunks = chunk_pages(pages, cfg(tokens=60, ratio=0.0))

    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.page == 1
    assert chunk.section == "Introduction"
    assert "alpha1" in chunk.text
    assert "kappa2" in chunk.text  # page 2 content merged into the first chunk


def test_sections_are_not_merged():
    pages = [
        make_page(
            1,
            [
                ("Introduction", "intro1 intro2 intro3 intro4"),
                ("Method", "method1 method2 method3 method4"),
                ("Results", "result1 result2 result3 result4"),
            ],
        )
    ]
    chunks = chunk_pages(pages, cfg(tokens=100, ratio=0.0))

    assert [chunk.section for chunk in chunks] == [
        "Introduction",
        "Method",
        "Results",
    ]
    assert all(chunk.page == 1 for chunk in chunks)
    assert "method1" not in chunks[0].text
    assert "result1" not in chunks[1].text


def test_section_is_carried_to_blocks_without_a_section():
    pages = [
        make_page(1, [("Method", "first paragraph of the method")]),
        make_page(2, [("", "second paragraph continues here")]),
    ]
    chunks = chunk_pages(pages, cfg(tokens=80, ratio=0.0))

    assert len(chunks) == 1
    assert chunks[0].section == "Method"
    assert chunks[0].page == 1
    assert "second paragraph" in chunks[0].text


def test_empty_pages_and_empty_blocks_are_skipped():
    pages = [
        PageContent(page=1, text="", blocks=[]),
        PageContent(
            page=2,
            text="   ",
            blocks=[TextBlock(page=2, text="   ", bbox=(0.0, 0.0, 1.0, 1.0))],
        ),
        PageContent(page=3, text="hello world", blocks=[]),
    ]
    chunks = chunk_pages(pages, cfg(tokens=50, ratio=0.1))

    assert len(chunks) == 1
    assert chunks[0].page == 3
    assert chunks[0].text == "hello world"
    assert all(chunk.text.strip() for chunk in chunks)


def test_block_page_is_used_when_provided():
    page = PageContent(
        page=4,
        text="orphan text",
        blocks=[
            TextBlock(
                page=5,
                text="block from page five",
                bbox=(0.0, 0.0, 10.0, 10.0),
                section="Annex",
            )
        ],
    )
    chunks = chunk_pages([page], cfg(tokens=50, ratio=0.0))

    assert len(chunks) == 1
    assert chunks[0].page == 5
    assert chunks[0].section == "Annex"


# ---------------------------------------------------------------------------
# Size / overlap
# ---------------------------------------------------------------------------


def test_chunk_sizes_respect_target_and_overlap_is_present():
    lines = [
        f"topic{index} word{index}a word{index}b word{index}c word{index}d"
        for index in range(10)
    ]
    pages = [make_page(1, [("Body", line) for line in lines])]
    target = 20
    chunks = chunk_pages(pages, cfg(tokens=target, ratio=0.25))

    assert len(chunks) > 2
    for chunk in chunks:
        assert chunk.text.strip()
        # Joined separators can add a token or two; stay close to the target.
        assert count_tokens(chunk.text) <= target + 4

    for first, second in zip(chunks, chunks[1:]):
        assert has_text_overlap(first.text, second.text)


def test_oversized_block_is_split_without_losing_text():
    words = [f"token{index}" for index in range(120)]
    pages = [make_page(1, [("Introduction", " ".join(words))])]
    target = 20
    chunks = chunk_pages(pages, cfg(tokens=target, ratio=0.2))

    assert len(chunks) > 1
    assert all(chunk.page == 1 for chunk in chunks)
    assert all(chunk.section == "Introduction" for chunk in chunks)
    assert all(count_tokens(chunk.text) <= target + 2 for chunk in chunks)

    joined = " ".join(chunk.text for chunk in chunks)
    for word in words:
        assert word in joined

    for first, second in zip(chunks, chunks[1:]):
        assert has_text_overlap(first.text, second.text)


# ---------------------------------------------------------------------------
# Determinism / indexes
# ---------------------------------------------------------------------------


def test_indexes_are_one_based_and_deterministic():
    pages = [
        make_page(
            1,
            [
                ("A", "one two three four five six"),
                ("A", "seven eight nine ten eleven twelve"),
                ("B", "thirteen fourteen fifteen sixteen"),
            ],
        ),
        make_page(2, [("B", "seventeen eighteen nineteen twenty")]),
    ]
    config = cfg(tokens=15, ratio=0.2)

    first = chunk_pages(pages, config)
    second = chunk_pages(pages, config)

    assert first == second
    assert [chunk.index for chunk in first] == list(range(1, len(first) + 1))
    assert len(first) > 1


def test_chunks_are_never_empty():
    pages = [
        make_page(1, [("Intro", "  "), ("Intro", "real content here")]),
        PageContent(page=2, text="", blocks=[]),
    ]
    chunks = chunk_pages(pages, cfg(tokens=50, ratio=0.1))

    assert chunks
    assert all(chunk.text.strip() for chunk in chunks)
    assert all(count_tokens(chunk.text) > 0 for chunk in chunks)
