"""End-to-end ingestion tests using fake embeddings and a test database.

These tests avoid downloading models and avoid Tesseract by injecting fake
providers. They exercise the real PostgreSQL schema, Chroma collections and the
on-disk pdf/ file layout.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from app.config import settings
from app.ingestion import pipeline
from app.ingestion.indexing import ChromaIndex
from app.ingestion.pipeline import (
    DuplicateDocumentError,
    IngestionError,
    delete_document,
    process_document,
    reindex_document,
    register_document_bytes,
    update_document_metadata,
)
from app.ingestion.validate import ValidationError
from app.llm import FakeLLM

TEST_DB_URL = "postgresql://postgres:123@127.0.0.1:5432/rag_test"


@pytest.fixture
def env(tmp_path, bow_embeddings):
    cfg = replace(
        settings,
        database_url=TEST_DB_URL,
        pdf_dir=tmp_path / "store",
        data_dir=tmp_path / "data",
        chroma_dir=tmp_path / "chroma",
        bm25_path=tmp_path / "data" / "bm25.pkl",
        embedding_provider="fake",
        llm_provider="fake",
        chunk_tokens=80,
        chunk_overlap_ratio=0.15,
        metadata_pages=2,
    )
    cfg.ensure_directories()
    embeddings = bow_embeddings
    index = ChromaIndex(cfg, embeddings)
    llm = FakeLLM()
    return cfg, index, llm, embeddings


def _register(cfg, path: Path, filename: str | None = None, **kwargs):
    return register_document_bytes(
        path.read_bytes(), filename or path.name, cfg, **kwargs
    )


def _status(document_id: int) -> dict:
    with psycopg.connect(TEST_DB_URL, row_factory=dict_row) as conn:
        return conn.execute(
            "SELECT status, status_detail FROM documents WHERE id = %s",
            (document_id,),
        ).fetchone()


def _fake_ocr(page, langs):
    return "Scanned page about neural networks and deep learning."


def test_native_ingestion_and_search(env, fixtures):
    cfg, index, llm, embeddings = env
    document = _register(cfg, fixtures["native"], author="A", year=2025)
    result = process_document(
        document["id"],
        cfg,
        llm=llm,
        embeddings=embeddings,
        index=index,
    )
    assert result.status == "indexed"
    assert result.chunks >= 1
    assert _status(document["id"])["status"] == "indexed"

    response = index.query_chunks("vector search academic documents", n_results=10)
    documents = response["documents"][0]
    metadatas = response["metadatas"][0]
    assert any("vector search" in text for text in documents)
    assert any(
        meta["page"] == 1 and "Introduction" in meta["section"]
        for meta in metadatas
    )


def test_scanned_page_is_ocred(env, fixtures):
    cfg, index, llm, embeddings = env
    document = _register(cfg, fixtures["scanned"], author="B", year=2024)
    result = process_document(
        document["id"],
        cfg,
        llm=llm,
        embeddings=embeddings,
        index=index,
        ocr_func=_fake_ocr,
    )
    assert result.status == "indexed"
    assert result.chunks >= 1
    assert 1 in result.detail["ocr_pages"]
    response = index.query_chunks("neural networks deep learning", n_results=10)
    assert any(
        "neural networks" in text.lower() for text in response["documents"][0]
    )


def test_figure_is_extracted_and_indexed(env, fixtures):
    cfg, index, llm, embeddings = env
    document = _register(cfg, fixtures["figure"], author="C", year=2023)
    result = process_document(
        document["id"],
        cfg,
        llm=llm,
        embeddings=embeddings,
        index=index,
    )
    assert result.status == "indexed"
    assert result.figures >= 1

    figures = index.all_figures()
    metadatas = [
        meta
        for meta in figures["metadatas"]
        if meta.get("document_id") == document["id"]
    ]
    assert metadatas
    assert any(
        "Figure 1" in meta.get("caption", "")
        or "architecture" in meta.get("description", "").lower()
        for meta in metadatas
    )
    assert all("bbox" in meta and meta["validated"] is False for meta in metadatas)


def test_three_fixtures_end_indexed(env, fixtures):
    cfg, index, llm, embeddings = env
    ids = []
    for key, author in (
        ("native", "Author Native"),
        ("scanned", "Author Scanned"),
        ("figure", "Author Figure"),
    ):
        document = _register(cfg, fixtures[key], author=author, year=2024)
        result = process_document(
            document["id"],
            cfg,
            llm=llm,
            embeddings=embeddings,
            index=index,
            ocr_func=_fake_ocr if key == "scanned" else None,
        )
        assert result.status == "indexed", (key, result.error)
        ids.append(document["id"])

    chunk_metadatas = index.all_chunks()["metadatas"]
    figure_metadatas = index.all_figures()["metadatas"]
    for document_id in ids:
        assert any(
            meta.get("document_id") == document_id for meta in chunk_metadatas
        )
    assert any(
        meta.get("document_id") == ids[2] for meta in figure_metadatas
    )
    assert len(chunk_metadatas) > len(ids)


def test_duplicate_is_rejected_without_a_new_row(env, fixtures):
    cfg, _, _, _ = env
    _register(cfg, fixtures["native"])
    with pytest.raises(DuplicateDocumentError):
        _register(cfg, fixtures["native"], filename="renamed.pdf")

    with psycopg.connect(TEST_DB_URL) as conn:
        count = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
    assert count == 1


def test_validation_rejects_non_pdf_and_oversize(env, fixtures):
    cfg, _, _, _ = env
    with pytest.raises(ValidationError) as invalid:
        register_document_bytes(b"not a pdf", "fake.pdf", cfg)
    assert invalid.value.code == "invalid_type"

    small_limit = replace(cfg, max_upload_mb=0)
    data = (fixtures["native"]).read_bytes()
    with pytest.raises(ValidationError) as too_large:
        register_document_bytes(data, "native.pdf", small_limit)
    assert too_large.value.code == "too_large"


def test_chunk_metadata_is_flat_and_complete(env, fixtures):
    cfg, index, llm, embeddings = env
    document = _register(cfg, fixtures["native"], author="D", year=2022)
    process_document(
        document["id"], cfg, llm=llm, embeddings=embeddings, index=index
    )
    chunks = index.all_chunks()
    metadatas = [
        meta
        for meta in chunks["metadatas"]
        if meta.get("document_id") == document["id"]
    ]
    assert metadatas
    required = {
        "document_id",
        "page",
        "section",
        "title",
        "author",
        "year",
        "filiere",
        "encadrant",
        "company",
        "keywords",
        "validated",
    }
    for meta in metadatas:
        assert required.issubset(meta)
        assert all(value is not None for value in meta.values())


def test_reindex_is_idempotent(env, fixtures):
    cfg, index, llm, embeddings = env
    document = _register(cfg, fixtures["native"])
    process_document(
        document["id"], cfg, llm=llm, embeddings=embeddings, index=index
    )
    before = set(index.all_chunks()["ids"])

    result = reindex_document(
        document["id"],
        cfg,
        llm=llm,
        embeddings=embeddings,
        index=index,
    )
    assert result.status == "indexed"
    after = set(index.all_chunks()["ids"])
    assert before == after
    assert len(after) == len(before)


def test_metadata_update_syncs_chroma(env, fixtures):
    cfg, index, llm, embeddings = env
    document = _register(cfg, fixtures["native"])
    process_document(
        document["id"], cfg, llm=llm, embeddings=embeddings, index=index
    )

    update_document_metadata(
        document["id"],
        {"name": "Updated Title", "author": "Updated Author", "year": 2026},
        cfg,
        index=index,
    )
    metadatas = [
        meta
        for meta in index.all_chunks()["metadatas"]
        if meta.get("document_id") == document["id"]
    ]
    assert metadatas
    assert all(meta["title"] == "Updated Title" for meta in metadatas)
    assert all(meta["author"] == "Updated Author" for meta in metadatas)
    assert all(meta["year"] == 2026 for meta in metadatas)


def test_failure_after_indexing_leaves_no_vectors(env, fixtures, monkeypatch):
    cfg, index, llm, embeddings = env
    document = _register(cfg, fixtures["native"])

    def boom(*args, **kwargs):
        raise RuntimeError("forced failure")

    monkeypatch.setattr(pipeline, "rebuild_bm25", boom)

    with pytest.raises(IngestionError):
        process_document(
            document["id"],
            cfg,
            llm=llm,
            embeddings=embeddings,
            index=index,
        )

    assert _status(document["id"])["status"] == "error"
    assert index.count("chunks") == 0
    assert index.count("figures") == 0


def test_delete_removes_database_vectors_and_file(env, fixtures):
    cfg, index, llm, embeddings = env
    document = _register(cfg, fixtures["native"])
    process_document(
        document["id"], cfg, llm=llm, embeddings=embeddings, index=index
    )
    stored = cfg.pdf_dir / f"{document['sha256']}.pdf"
    assert stored.exists()

    delete_document(document["id"], cfg, index=index)

    assert not stored.exists()
    assert index.count("chunks") == 0
    with psycopg.connect(TEST_DB_URL) as conn:
        count = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
    assert count == 0
