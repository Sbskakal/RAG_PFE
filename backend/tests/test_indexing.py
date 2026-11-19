"""Tests for the Chroma indexing layer (offline, fake embeddings only)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.config import settings
from app.ingestion.embeddings import FakeEmbeddings
from app.ingestion.indexing import ChromaIndex
from app.ingestion.types import Chunk, FigureInfo


DOCUMENT = {
    "document_id": "doc-1",
    "title": "Transformers for Translation",
    "author": "A. Researcher",
    "year": 2023,
    "filiere": "GL",
    "encadrant": "Prof. X",
    "company": None,
    "keywords": ["transformers", "NLP", "translation"],
    "validated": False,
}


def make_chunks() -> list[Chunk]:
    return [
        Chunk(
            index=0,
            text="Deep learning transformer attention mechanism for translation.",
            page=1,
            section="Introduction",
        ),
        Chunk(
            index=1,
            text="Cooking recipes with tomatoes, basil and olive oil.",
            page=2,
            section="Appendix",
        ),
        Chunk(
            index=2,
            text="Marine biology studies coral reefs and ocean ecosystems.",
            page=3,
            section="Related work",
        ),
    ]


def make_figures() -> list[FigureInfo]:
    return [
        FigureInfo(
            page=2,
            bbox=(1.0, 2.0, 3.0, 4.0),
            kind="table",
            caption="Table 1: translation scores",
            description="BLEU scores per language pair",
            validated=True,
            description_validated=False,
        )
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
    # A persistent client under the test's tmp_path keeps every test isolated
    # (EphemeralClient instances share one in-memory system in Chroma 1.5.x).
    return ChromaIndex(cfg=cfg, embeddings=FakeEmbeddings(dim=32))


def _all_metadata(index: ChromaIndex) -> list[dict]:
    chunks = index.all_chunks().get("metadatas") or []
    figures = index.all_figures().get("metadatas") or []
    return list(chunks) + list(figures)


def test_index_document_creates_deterministic_ids(index):
    result = index.index_document(DOCUMENT, make_chunks(), make_figures())

    assert result == {"document_id": "doc-1", "chunks": 3, "figures": 1}
    chunk_ids = index.all_chunks()["ids"]
    figure_ids = index.all_figures()["ids"]
    assert sorted(chunk_ids) == ["doc-1:c:0", "doc-1:c:1", "doc-1:c:2"]
    assert figure_ids == ["doc-1:f:1"]  # 1-based figure ids
    assert index.count("chunks") == 3
    assert index.count("figures") == 1


def test_reingestion_is_idempotent(index):
    index.index_document(DOCUMENT, make_chunks(), make_figures())
    index.index_document(DOCUMENT, make_chunks(), make_figures())

    assert index.count("chunks") == 3
    assert index.count("figures") == 1
    assert len(set(index.all_chunks()["ids"])) == 3


def test_metadata_is_flat_and_has_no_none(index):
    index.index_document(DOCUMENT, make_chunks(), make_figures())

    for metadata in _all_metadata(index):
        assert metadata["document_id"] == "doc-1"
        assert metadata["company"] == ""  # None rendered as an empty string
        for value in metadata.values():
            assert value is not None
            assert not isinstance(value, (list, tuple, set, dict))
            assert isinstance(value, (str, int, float, bool))

    chunk_meta = index.all_chunks()["metadatas"][0]
    assert chunk_meta["keywords"] == "transformers, NLP, translation"
    assert chunk_meta["validated"] is False
    assert chunk_meta["title"] == "Transformers for Translation"
    assert chunk_meta["year"] == 2023

    figure_meta = index.all_figures()["metadatas"][0]
    assert figure_meta["bbox"] == "1.0,2.0,3.0,4.0"
    assert figure_meta["figure_index"] == 1
    assert figure_meta["validated"] is True
    assert figure_meta["description_validated"] is False


def test_figure_document_combines_caption_and_description(index):
    index.index_document(DOCUMENT, [], make_figures())
    documents = index.all_figures()["documents"]
    assert documents == ["Table 1: translation scores\nBLEU scores per language pair"]


def test_query_chunks_finds_relevant_chunk(index):
    index.index_document(DOCUMENT, make_chunks(), make_figures())

    result = index.query_chunks("transformer attention mechanism", n_results=2)

    assert result["ids"][0][0] == "doc-1:c:0"
    assert "transformer" in result["documents"][0][0].lower()
    distances = result["distances"][0]
    assert distances[0] <= distances[1]


def test_update_metadata_syncs_all_chunks_and_figures(index):
    index.index_document(DOCUMENT, make_chunks(), make_figures())

    updated = index.update_metadata(
        "doc-1",
        {
            "filiere": "AI",
            "validated": True,
            "description_validated": True,
            "keywords": ["updated", "keywords"],
            "company": None,  # ignored
        },
    )

    assert updated == 4  # 3 chunks + 1 figure
    for metadata in _all_metadata(index):
        assert metadata["filiere"] == "AI"
        assert metadata["validated"] is True
        assert metadata["description_validated"] is True
        assert metadata["keywords"] == "updated, keywords"
        assert metadata["company"] == ""  # unchanged, None never written
        for value in metadata.values():
            assert value is not None


def test_update_metadata_does_not_move_documents(index):
    index.index_document(DOCUMENT, make_chunks(), make_figures())
    index.update_metadata("doc-1", {"document_id": "hacked"})
    assert all(
        metadata["document_id"] == "doc-1"
        for metadata in _all_metadata(index)
    )


def test_get_metadatas_returns_both_collections(index):
    index.index_document(DOCUMENT, make_chunks(), make_figures())
    result = index.get_metadatas("doc-1")
    assert len(result["chunks"]) == 3
    assert len(result["figures"]) == 1


def test_delete_document_removes_all_vectors(index):
    index.index_document(DOCUMENT, make_chunks(), make_figures())

    index.delete_document("doc-1")

    assert index.count("chunks") == 0
    assert index.count("figures") == 0
    assert index.all_chunks()["ids"] == []
    assert index.all_figures()["ids"] == []

    # Deleting again (or an unknown document) is harmless.
    index.delete_document("doc-1")
    index.delete_document("unknown")
    assert index.count("chunks") == 0


def test_persistent_client_constructor_uses_config_path(cfg):
    persistent = ChromaIndex(cfg=cfg, embeddings=FakeEmbeddings(dim=16))
    persistent.index_document(DOCUMENT, make_chunks(), make_figures())

    assert persistent.count("chunks") == 3
    assert (cfg.chroma_dir / "chroma.sqlite3").exists()

    reopened = ChromaIndex(cfg=cfg, embeddings=FakeEmbeddings(dim=16))
    assert reopened.count("chunks") == 3


def test_reopening_verifies_and_updates_embedding_model_metadata(cfg):
    first = ChromaIndex(cfg=cfg, embeddings=FakeEmbeddings(dim=32))
    assert first.chunks.metadata["embedding_model"] == "fake-32"

    second = ChromaIndex(cfg=cfg, embeddings=FakeEmbeddings(dim=16))
    assert second.chunks.metadata["embedding_model"] == "fake-16"
    assert second.figures.metadata["embedding_model"] == "fake-16"


def test_integer_document_id_and_name_title_fallback(index):
    """PostgreSQL ids are integers and the SQL column is called ``name``."""
    document = {
        "id": 42,
        "name": "Integer Document",
        "author": "C. Researcher",
        "year": 2021,
        "filiere": "GL",
        "encadrant": "",
        "company": "",
        "keywords": "one, two",
        "validated": False,
    }

    index.index_document(document, make_chunks()[:1], make_figures())

    chunk_meta = index.all_chunks()["metadatas"][0]
    figure_meta = index.all_figures()["metadatas"][0]
    assert chunk_meta["document_id"] == 42
    assert figure_meta["document_id"] == 42
    assert chunk_meta["title"] == "Integer Document"
    assert index.all_chunks()["ids"] == ["42:c:0"]

    assert index.update_metadata(42, {"filiere": "AI"}) == 2
    assert index.get_metadatas(42)["chunks"][0]["filiere"] == "AI"

    index.delete_document(42)
    assert index.count("chunks") == 0
    assert index.count("figures") == 0


def test_missing_document_id_is_rejected(index):
    with pytest.raises(ValueError):
        index.index_document({"title": "no id"}, [], [])
