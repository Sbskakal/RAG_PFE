"""Section-aware, token-bounded chunking for the RAG pipeline.

Text blocks are traversed in reading order and grouped by section. Chunks never
cross a section boundary, may span page boundaries, and always record the page
of their first token. A deterministic overlap (a fraction of the target size)
keeps context across chunk boundaries.
"""

from __future__ import annotations

import math

from ..config import settings
from .types import Chunk, PageContent

__all__ = ["chunk_pages", "count_tokens"]


# ---------------------------------------------------------------------------
# Token counting (tiktoken when available, ~4 chars/token otherwise)
# ---------------------------------------------------------------------------

_ENCODER = None
_ENCODER_READY = False
_CHARS_PER_TOKEN = 4


def _encoder():
    """Lazily load tiktoken without failing the pipeline on any problem."""
    global _ENCODER, _ENCODER_READY
    if not _ENCODER_READY:
        _ENCODER_READY = True
        try:  # pragma: no cover - depends on the environment
            import tiktoken

            _ENCODER = tiktoken.get_encoding("cl100k_base")
        except Exception:  # noqa: BLE001 - missing package or offline cache
            _ENCODER = None
    return _ENCODER


def count_tokens(text: str) -> int:
    """Approximate token count; deterministic across runs."""
    if not text:
        return 0
    encoder = _encoder()
    if encoder is not None:
        try:
            return len(encoder.encode(text, disallowed_special=()))
        except Exception:  # pragma: no cover - defensive
            pass
    return max(1, math.ceil(len(text) / _CHARS_PER_TOKEN))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def chunk_pages(pages: list[PageContent], cfg=settings) -> list[Chunk]:
    """Split page contents into section-aware chunks.

    Args:
        pages: extracted pages; ordered by page number internally.
        cfg: settings with ``chunk_tokens`` and ``chunk_overlap_ratio``.

    Returns:
        Chunks with deterministic 1-based indexes. ``Chunk.page`` is the page
        where the chunk starts and ``Chunk.section`` the section at its start.
    """
    try:
        target = max(1, int(getattr(cfg, "chunk_tokens", 500)))
    except (TypeError, ValueError):
        target = 500
    try:
        ratio = float(getattr(cfg, "chunk_overlap_ratio", 0.12))
    except (TypeError, ValueError):
        ratio = 0.12
    if ratio < 0.0:
        ratio = 0.0
    overlap = int(round(target * ratio))
    # Overlap must leave room for progress (stride >= 1 token).
    overlap = max(0, min(overlap, target - 1))

    units = _collect_units(pages)
    pieces: list[tuple[int, str, str]] = []  # (page, section, text)

    for section, run in _group_by_section(units):
        for page, text in _chunk_run(run, target, overlap):
            if text.strip():
                pieces.append((page, section, text.strip()))

    return [
        Chunk(index=index, text=text, page=page, section=section)
        for index, (page, section, text) in enumerate(pieces, start=1)
    ]


# ---------------------------------------------------------------------------
# Unit collection
# ---------------------------------------------------------------------------


def _collect_units(pages: list[PageContent]) -> list[dict]:
    """Flatten pages/blocks into ordered text units carrying page + section."""
    units: list[dict] = []
    current_section = ""
    ordered = sorted(pages, key=lambda page: getattr(page, "page", 0))
    for page in ordered:
        page_number = getattr(page, "page", 0)
        blocks = [
            block
            for block in (getattr(page, "blocks", None) or [])
            if (getattr(block, "text", "") or "").strip()
        ]
        if not blocks:
            text = " ".join((getattr(page, "text", "") or "").split())
            if text:
                units.append(
                    {"page": page_number, "section": current_section, "text": text}
                )
            continue
        for block in blocks:
            section = (getattr(block, "section", "") or "").strip()
            if section:
                current_section = section
            text = " ".join((getattr(block, "text", "") or "").split())
            if not text:
                continue
            block_page = getattr(block, "page", 0) or page_number
            units.append(
                {"page": block_page, "section": current_section, "text": text}
            )
    return units


def _group_by_section(units: list[dict]) -> list[tuple[str, list[dict]]]:
    groups: list[tuple[str, list[dict]]] = []
    for unit in units:
        section = unit["section"]
        if groups and groups[-1][0] == section:
            groups[-1][1].append(unit)
        else:
            groups.append((section, [unit]))
    return groups


# ---------------------------------------------------------------------------
# Chunk assembly
# ---------------------------------------------------------------------------


def _chunk_run(run: list[dict], target: int, overlap: int) -> list[tuple[int, str]]:
    """Chunk one same-section run, emitting ``(first_page, text)`` pairs."""
    out: list[tuple[int, str]] = []
    buffer: list[dict] = []
    buffer_tokens = 0
    new_units = 0  # units added since the last flush (carry units excluded)

    def flush() -> None:
        nonlocal buffer, buffer_tokens, new_units
        if not buffer or new_units == 0:
            # Nothing new to emit (buffer holds overlap only): drop it.
            buffer = []
            buffer_tokens = 0
            new_units = 0
            return

        text = " ".join(unit["text"] for unit in buffer).strip()
        if text:
            out.append((buffer[0]["page"], text))

        # Carry the most recent whole units that fit in the overlap budget.
        carry: list[dict] = []
        carry_tokens = 0
        for unit in reversed(buffer):
            if carry_tokens + unit["tokens"] <= overlap:
                carry.insert(0, unit)
                carry_tokens += unit["tokens"]
            else:
                break

        # A single large unit may not fit; keep a token-sized tail instead.
        if overlap > 0 and not carry and buffer:
            tail = _tail_tokens(buffer[-1]["text"], overlap)
            if tail:
                carry = [
                    {
                        "page": buffer[-1]["page"],
                        "text": tail,
                        "tokens": count_tokens(tail),
                    }
                ]
                carry_tokens = carry[0]["tokens"]

        buffer = carry
        buffer_tokens = carry_tokens
        new_units = 0

    for unit in run:
        unit_tokens = count_tokens(unit["text"])
        entry = {**unit, "tokens": unit_tokens}

        if unit_tokens > target:
            # Oversized block: flush what came before, then split the block.
            flush()
            buffer = []
            buffer_tokens = 0
            new_units = 0
            pieces = _split_text(unit["text"], target, overlap)
            for piece in pieces:
                if piece.strip():
                    out.append((unit["page"], piece.strip()))
            # Seed the next chunk with the tail of the last piece.
            if overlap > 0 and pieces:
                tail = _tail_tokens(pieces[-1], overlap)
                if tail:
                    buffer = [
                        {
                            "page": unit["page"],
                            "text": tail,
                            "tokens": count_tokens(tail),
                        }
                    ]
                    buffer_tokens = buffer[0]["tokens"]
            new_units = 0
            continue

        if buffer and buffer_tokens + unit_tokens > target:
            if new_units > 0:
                flush()
            # Buffer may now be overlap-only; trim it so the unit still fits.
            while buffer and buffer_tokens + unit_tokens > target:
                dropped = buffer.pop(0)
                buffer_tokens -= dropped["tokens"]
            if not buffer:
                buffer_tokens = 0

        buffer.append(entry)
        buffer_tokens += unit_tokens
        new_units += 1

    flush()
    return out


# ---------------------------------------------------------------------------
# Splitting oversized text
# ---------------------------------------------------------------------------


def _split_text(text: str, target: int, overlap: int) -> list[str]:
    """Split a single oversized text into ``target``-token windows."""
    encoder = _encoder()
    if encoder is not None:
        try:
            ids = encoder.encode(text, disallowed_special=())
        except Exception:  # pragma: no cover - defensive
            ids = None
        if ids is not None:
            if len(ids) <= target:
                return [text]
            stride = max(1, target - overlap)
            pieces: list[str] = []
            start = 0
            while start < len(ids):
                end = min(start + target, len(ids))
                piece = encoder.decode(ids[start:end]).strip()
                if piece:
                    pieces.append(piece)
                if end >= len(ids):
                    break
                start += stride
            return pieces

    # Character-based fallback (~4 chars/token).
    if count_tokens(text) <= target:
        return [text]
    char_target = max(1, target * _CHARS_PER_TOKEN)
    char_overlap = max(0, overlap * _CHARS_PER_TOKEN)
    stride = max(1, char_target - char_overlap)
    pieces = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + char_target, length)
        if end < length:
            whitespace = text.rfind(" ", start + 1, end)
            if whitespace > start:
                end = whitespace
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= length:
            break
        start = max(end - char_overlap, start + 1)
    return pieces


def _tail_tokens(text: str, tokens: int) -> str:
    """Return the last ``tokens`` tokens of ``text`` (word-safe fallback)."""
    if tokens <= 0 or not text:
        return ""
    encoder = _encoder()
    if encoder is not None:
        try:
            ids = encoder.encode(text, disallowed_special=())
            if len(ids) <= tokens:
                return text
            return encoder.decode(ids[-tokens:]).strip()
        except Exception:  # pragma: no cover - defensive
            pass

    chars = max(1, tokens * _CHARS_PER_TOKEN)
    tail = text[-chars:]
    whitespace = tail.find(" ")
    if whitespace > 0:
        tail = tail[whitespace + 1 :]
    return tail.strip()
