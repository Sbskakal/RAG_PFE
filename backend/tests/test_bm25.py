"""Tests for the BM25 lexical index (offline, fake embeddings only)."""

from __future__ import annotations

import pickle
from dataclasses import replace

import pytest

from app.config import settings
from app.ingestion.bm25_index import (
    ensure_bm25,
    load_or_rebuild_bm25,
    rebuild_bm25,
    search_bm25,
    tokenize,
)
from app.ingestion.embeddings import FakeEmbeddings
from app.ingestion.indexing import ChromaIndex
from app.ingestion.types import Chunk


DOCUMENT = {
    "document_id": "doc-bm25",
    "title": "Lexical Retrieval",
    "author": "B. Researcher",
    "year": 2024,
    "filiere": "GL",
    "encadrant": "Prof. Y",
    "company": "",
    "keywords": ["bm25", "retrieval"],
    "validated": False,
}

CHUNKS = [
    Chunk(
        index=0,
        text="Transformer models use self attention for machine translation tasks.",
        page=1,
        section="Introduction",
    ),
    Chunk(
        index=1,
        text="Cooking recipes with tomatoes and basil.",
        page=2,
        section="Appendix",
    ),
    Chunk(
        index=2,
        text="Marine biology studies coral reefs and ocean ecosystems.",
        page=3,
        section="Related work",
    ),
    Chunk(
        index=3,
        text="Graph neural networks propagate messages between nodes.",
        page=4,
        section="Related work",
    ),
]


@pytest.fixture
def cfg(tmp_path):
    return replace(
        settings,
        data_dir=tmp_path,
        chroma_dir=tmp_path / "chroma",
        bm25_path=tmp_path / "bm25.pkl",
        embedding_provider="fake",
        embedding_batch_size=2,
    )


@pytest.fixture
def index(cfg):
    # Persistent client under the unique tmp_path: Chroma 1.5 EphemeralClient
    # instances share one in-memory system, which would leak between tests.
    instance = ChromaIndex(cfg=cfg, embeddings=FakeEmbeddings(dim=32))
    instance.index_document(DOCUMENT, CHUNKS, [])
    return instance


@pytest.fixture
def empty_index(cfg):
    return ChromaIndex(cfg=cfg, embeddings=FakeEmbeddings(dim=32))


def test_tokenize_lowercases_and_extracts_words():
    assert tokenize("Hello, World! 42 tokens_like_this") == [
        "hello",
        "world",
        "42",
        "tokens_like_this",
    ]
    assert tokenize("") == []


def test_rebuild_creates_and_persists_payload(index, cfg):
    payload = rebuild_bm25(index, cfg)

    assert cfg.bm25_path.exists()
    assert payload["model_name"] == "BM25Okapi"
    assert len(payload["documents"]) == 4
    assert len(payload["metadatas"]) == 4
    assert len(payload["tokens"]) == 4
    assert "transformer" in payload["tokens"][0]

    with open(cfg.bm25_path, "rb") as handle:
        stored = pickle.load(handle)
    assert stored["documents"] == payload["documents"]
    assert stored["tokens"] == payload["tokens"]
    assert stored["metadatas"][0]["document_id"] == "doc-bm25"


def test_search_ranks_relevant_chunk_first(index, cfg):
    rebuild_bm25(index, cfg)

    results = search_bm25(
        "transformer attention translation", cfg=cfg, n=3
    )

    assert results
    assert "transformer" in results[0]["text"].lower()
    assert results[0]["metadata"]["document_id"] == "doc-bm25"
    scores = [result["score"] for result in results]
    assert scores == sorted(scores, reverse=True)
    assert all(score > 0 for score in scores)


def test_search_finds_other_topic(index, cfg):
    rebuild_bm25(index, cfg)
    results = search_bm25("coral reefs ecosystems", cfg=cfg, n=1)
    assert results
    assert "marine" in results[0]["text"].lower()


def test_load_or_rebuild_builds_when_missing(index, cfg):
    assert not cfg.bm25_path.exists()
    payload = load_or_rebuild_bm25(index, cfg)
    assert cfg.bm25_path.exists()
    assert len(payload["documents"]) == 4


def test_load_or_rebuild_loads_existing_file(index, cfg):
    rebuild_bm25(index, cfg)
    first_mtime = cfg.bm25_path.stat().st_mtime_ns

    payload = load_or_rebuild_bm25(index, cfg)

    assert payload["documents"]
    # A load must not rewrite the file.
    assert cfg.bm25_path.stat().st_mtime_ns == first_mtime


def test_ensure_bm25_force_rebuilds(index, cfg):
    rebuild_bm25(index, cfg)
    payload = ensure_bm25(index, cfg, force=True)
    assert len(payload["tokens"]) == 4


def test_search_rebuilds_missing_index_when_given_index(index, cfg):
    assert not cfg.bm25_path.exists()
    results = search_bm25(
        "graph neural networks", cfg=cfg, n=2, index=index
    )
    assert cfg.bm25_path.exists()
    assert results
    assert "graph" in results[0]["text"].lower()


def test_search_without_index_and_missing_file_raises(cfg):
    with pytest.raises(RuntimeError, match="BM25 index not found"):
        search_bm25("anything", cfg=cfg)


def test_empty_corpus_rebuild_and_search(empty_index, cfg):
    payload = rebuild_bm25(empty_index, cfg)
    assert payload["documents"] == []
    assert payload["tokens"] == []
    assert cfg.bm25_path.exists()
    assert search_bm25("anything", cfg=cfg) == []


def test_empty_query_returns_no_results(index, cfg):
    rebuild_bm25(index, cfg)
    assert search_bm25("", cfg=cfg) == []
    assert search_bm25("!!!", cfg=cfg) == []


def test_corrupt_index_is_rebuilt(index, cfg):
    cfg.bm25_path.write_bytes(b"not a pickle")
    payload = load_or_rebuild_bm25(index, cfg)
    assert len(payload["tokens"]) == 4
