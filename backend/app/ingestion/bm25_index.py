"""Lexical (BM25) index built from the Chroma chunk collection.

The BM25 corpus is persisted next to the Chroma data so retrieval can combine
dense and sparse results.  Only the tokenized corpus and the aligned documents/
metadatas are stored; the ``BM25Okapi`` model itself is rebuilt cheaply on
load from those tokens.

The module depends on ``rank_bm25`` but imports nothing from Chroma directly
except through the :class:`~app.ingestion.indexing.ChromaIndex` instance passed
in by the caller.
"""

from __future__ import annotations

import os
import pickle
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rank_bm25 import BM25Okapi

from ..config import Settings, settings

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .indexing import ChromaIndex

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)
_DEFAULT_MODEL = "BM25Okapi"


def tokenize(text: str) -> list[str]:
    """Lowercase word tokenization (letters/digits/underscore sequences)."""
    return _TOKEN_RE.findall((text or "").lower())


def _chunk_corpus(
    index: "ChromaIndex",
) -> tuple[list[str], list[dict[str, Any]]]:
    """Return aligned ``(documents, metadatas)`` from the chunk collection."""
    result = index.all_chunks()
    documents = list(result.get("documents") or [])
    metadatas = list(result.get("metadatas") or [])

    # Chroma always keeps the lists aligned, but be defensive about ``None``
    # entries (e.g. documents stored exactly as empty strings).
    documents = ["" if document is None else str(document) for document in documents]
    metadatas = [metadata or {} for metadata in metadatas]

    aligned = min(len(documents), len(metadatas))
    return documents[:aligned], metadatas[:aligned]


def _build_payload(documents: list[str], metadatas: list[dict[str, Any]]) -> dict:
    return {
        "documents": documents,
        "metadatas": metadatas,
        "tokens": [tokenize(document) for document in documents],
        "model_name": _DEFAULT_MODEL,
    }


def rebuild_bm25(
    index: "ChromaIndex", cfg: Settings = settings
) -> dict[str, Any]:
    """Recompute the BM25 corpus from Chroma and persist it to ``cfg.bm25_path``.

    Returns the persisted payload.  Writing goes through a temporary file +
    ``os.replace`` so readers never observe a half-written index.
    """
    documents, metadatas = _chunk_corpus(index)
    payload = _build_payload(documents, metadatas)

    path = Path(cfg.bm25_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    with open(tmp_path, "wb") as handle:
        pickle.dump(payload, handle, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp_path, path)
    return payload


def _load_payload(cfg: Settings) -> dict[str, Any]:
    with open(cfg.bm25_path, "rb") as handle:
        payload = pickle.load(handle)
    if not isinstance(payload, dict) or "tokens" not in payload:
        raise ValueError(f"Invalid BM25 index payload at {cfg.bm25_path}")
    payload.setdefault("documents", [])
    payload.setdefault("metadatas", [])
    payload.setdefault("model_name", _DEFAULT_MODEL)
    return payload


def load_or_rebuild_bm25(
    index: "ChromaIndex", cfg: Settings = settings
) -> dict[str, Any]:
    """Load the persisted index, rebuilding it when missing or unreadable."""
    path = Path(cfg.bm25_path)
    if path.exists():
        try:
            return _load_payload(cfg)
        except Exception:
            # Corrupt/stale pickle: fall back to a fresh rebuild.
            pass
    return rebuild_bm25(index, cfg)


def ensure_bm25(
    index: "ChromaIndex", cfg: Settings = settings, force: bool = False
) -> dict[str, Any]:
    """Helper guaranteeing a usable BM25 index exists on disk."""
    if force:
        return rebuild_bm25(index, cfg)
    return load_or_rebuild_bm25(index, cfg)


def search_bm25(
    query: str,
    cfg: Settings = settings,
    n: int = 10,
    index: "ChromaIndex | None" = None,
) -> list[dict[str, Any]]:
    """Rank persisted chunks against ``query``.

    Returns up to ``n`` dicts ``{"text", "metadata", "score"}`` ordered by
    descending score.  Non-positive scores are dropped (they carry no lexical
    evidence).  When the index file is missing, pass ``index`` to rebuild it
    automatically; otherwise a ``RuntimeError`` explains how to rebuild.
    """
    path = Path(cfg.bm25_path)
    if path.exists():
        try:
            payload = _load_payload(cfg)
        except Exception:
            if index is None:
                raise
            payload = rebuild_bm25(index, cfg)
    elif index is not None:
        payload = rebuild_bm25(index, cfg)
    else:
        raise RuntimeError(
            f"BM25 index not found at {path}; call rebuild_bm25(index, cfg) "
            "or pass index=... to search_bm25"
        )

    tokenized_corpus: list[list[str]] = list(payload.get("tokens") or [])
    if not tokenized_corpus or not any(tokenized_corpus):
        return []

    query_tokens = tokenize(query)
    if not query_tokens:
        return []

    bm25 = BM25Okapi(tokenized_corpus)
    scores = bm25.get_scores(query_tokens)

    documents: list[str] = list(payload.get("documents") or [])
    metadatas: list[dict[str, Any]] = list(payload.get("metadatas") or [])

    ranked = sorted(
        range(len(scores)), key=lambda i: float(scores[i]), reverse=True
    )
    limit = max(0, int(n))
    results: list[dict[str, Any]] = []
    for position in ranked:
        score = float(scores[position])
        if score <= 0.0:
            continue
        results.append(
            {
                "text": documents[position] if position < len(documents) else "",
                "metadata": (
                    metadatas[position] if position < len(metadatas) else {}
                ),
                "score": score,
            }
        )
        if len(results) >= limit:
            break
    return results
