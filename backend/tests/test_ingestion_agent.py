"""Tests for the isolated LangGraph ingestion path.

Fake embeddings/LLM keep these deterministic and offline. Docker PostgreSQL is
required, so the module is marked integration.
"""

from __future__ import annotations

import json
import pickle
from dataclasses import replace

import psycopg
import pytest

from app.config import settings
from app.ingestion.indexing import ChromaIndex
from app.ingestion.pipeline import process_document, register_document
from app.ingestion.validate import ValidationError
from app.ingestion_agent.checkpoints import checkpointer_context
from app.ingestion_agent.graph import build_context, build_graph
from app.ingestion_agent.settings import AgenticSettings
from app.llm import FakeLLM

pytestmark = pytest.mark.integration


class CountingOCR:
    def __init__(self, text: str):
        self.text = text
        self.calls = 0

    def __call__(self, page, langs, *args, **kwargs):
        self.calls += 1
        return self.text


class CountingLLM(FakeLLM):
    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        self.prompts.append(prompt)
        return super().complete(prompt, image_png=image_png)


class UnreadableLLM(FakeLLM):
    def __init__(self):
        self.ocr_checks = 0

    def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        if "AGENTIC_OCR_CHECK" in prompt:
            self.ocr_checks += 1
            return "UNREADABLE"
        return super().complete(prompt, image_png=image_png)


def _fake_ocr(page, langs, *args, **kwargs):
    return "Scanned page about neural networks and deep learning."


def _retry_ocr(page, langs, dpi):
    return "Readable text after OCR retry with a higher DPI."


@pytest.fixture
def agentic_env(tmp_path, test_db_url, bow_embeddings):
    cfg = replace(
        settings,
        database_url=test_db_url,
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
    agentic = AgenticSettings(
        base=cfg,
        enabled=False,
        llm_routing=False,
        max_retries=1,
        collection_suffix="_agentic",
        checkpointer="memory",
        sqlite_path=tmp_path / "data" / "agentic_checkpoints.sqlite",
        bm25_path=tmp_path / "data" / "bm25_agentic.pkl",
        ocr_retry_dpi=300,
        ocr_retry_langs="",
    )
    agentic.ensure_directories()
    embeddings = bow_embeddings
    index = ChromaIndex(
        cfg,
        embeddings,
        collection_suffix="_agentic",
    )
    return cfg, agentic, embeddings, index, FakeLLM()


def _context(cfg, agentic, llm, embeddings, index, ocr=None, retry=None):
    return build_context(
        agentic,
        cfg=cfg,
        llm=llm,
        embeddings=embeddings,
        index=index,
        ocr_func=ocr,
        ocr_retry_func=retry,
    )


def _invoke(ctx, document, path, graph=None):
    graph = graph or build_graph(ctx)
    return graph.invoke(
        {
            "document_id": document["id"],
            "document": document,
            "source_path": str(path),
        },
        config={"configurable": {"thread_id": str(document["id"])}},
    )


def _chunks(index: ChromaIndex, document_id: int) -> list[dict]:
    result = index.all_chunks()
    items = []
    for chunk_id, metadata, text in zip(
        result["ids"], result["metadatas"], result["documents"]
    ):
        if metadata.get("document_id") == document_id:
            items.append(
                {"id": chunk_id, "metadata": metadata, "text": text}
            )
    return sorted(items, key=lambda item: item["id"])


def _figures(index: ChromaIndex, document_id: int) -> list[dict]:
    result = index.all_figures()
    items = []
    for figure_id, metadata, text in zip(
        result["ids"], result["metadatas"], result["documents"]
    ):
        if metadata.get("document_id") == document_id:
            items.append(
                {"id": figure_id, "metadata": metadata, "text": text}
            )
    return sorted(items, key=lambda item: item["id"])


@pytest.mark.parametrize("fixture_name", ["native", "scanned", "figure"])
def test_parity_with_raw_pipeline(agentic_env, fixtures, fixture_name):
    cfg, agentic, embeddings, index, llm = agentic_env
    path = fixtures[fixture_name]
    ocr = _fake_ocr if fixture_name == "scanned" else None
    document = register_document(path, cfg, author="Author", year=2025)

    ctx = _context(cfg, agentic, llm, embeddings, index, ocr=ocr)
    final = _invoke(ctx, document, path)
    assert final["final_status"] == "indexed"

    raw_index = ChromaIndex(cfg, embeddings)
    process_document(
        document["id"],
        cfg,
        llm=llm,
        embeddings=embeddings,
        index=raw_index,
        ocr_func=ocr,
    )

    agentic_chunks = _chunks(index, document["id"])
    raw_chunks = _chunks(raw_index, document["id"])
    assert [item["id"] for item in agentic_chunks] == [
        item["id"] for item in raw_chunks
    ]
    assert [item["metadata"] for item in agentic_chunks] == [
        item["metadata"] for item in raw_chunks
    ]
    assert [item["text"] for item in agentic_chunks] == [
        item["text"] for item in raw_chunks
    ]

    agentic_figures = _figures(index, document["id"])
    raw_figures = _figures(raw_index, document["id"])
    assert [item["id"] for item in agentic_figures] == [
        item["id"] for item in raw_figures
    ]
    assert [item["metadata"] for item in agentic_figures] == [
        item["metadata"] for item in raw_figures
    ]

    with open(cfg.bm25_path, "rb") as handle:
        raw_bm25 = pickle.load(handle)
    with open(agentic.bm25_path, "rb") as handle:
        agentic_bm25 = pickle.load(handle)
    assert sorted(raw_bm25["documents"]) == sorted(
        agentic_bm25["documents"]
    )
    assert sorted(
        (json.dumps(item, sort_keys=True) for item in raw_bm25["metadatas"])
    ) == sorted(
        (
            json.dumps(item, sort_keys=True)
            for item in agentic_bm25["metadatas"]
        )
    )


def test_duplicate_stops_before_writes(agentic_env, fixtures, test_db_url):
    cfg, agentic, embeddings, index, llm = agentic_env
    register_document(fixtures["native"], cfg)

    ctx = _context(cfg, agentic, llm, embeddings, index)
    graph = build_graph(ctx)
    final = graph.invoke(
        {"source_path": str(fixtures["native"])},
        config={"configurable": {"thread_id": "duplicate-test"}},
    )
    assert final.get("duplicate") is True
    with psycopg.connect(test_db_url) as conn:
        count = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
    assert count == 1
    assert index.count("chunks") == 0


def test_invalid_file_leaves_no_ghost(agentic_env, tmp_path, test_db_url):
    cfg, _, _, _, _ = agentic_env
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a PDF")
    with pytest.raises(ValidationError):
        register_document(bad, cfg)
    with psycopg.connect(test_db_url) as conn:
        count = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
    assert count == 0


def test_postgres_checkpointer_setup(agentic_env):
    pytest.importorskip("langgraph.checkpoint.postgres")
    cfg, agentic, _, _, _ = agentic_env
    agentic = replace(agentic, checkpointer="postgres")
    with checkpointer_context(agentic) as saver:
        assert saver is not None


def test_ocr_only_on_scanned_page(agentic_env, fixtures):
    cfg, agentic, embeddings, index, llm = agentic_env

    native_ocr = CountingOCR("unused")
    native_doc = register_document(fixtures["native"], cfg)
    _invoke(
        _context(cfg, agentic, llm, embeddings, index, ocr=native_ocr),
        native_doc,
        fixtures["native"],
    )
    assert native_ocr.calls == 0

    scanned_ocr = CountingOCR(
        "Scanned page about neural networks and deep learning."
    )
    scanned_doc = register_document(fixtures["scanned"], cfg)
    _invoke(
        _context(cfg, agentic, llm, embeddings, index, ocr=scanned_ocr),
        scanned_doc,
        fixtures["scanned"],
    )
    assert scanned_ocr.calls >= 1


def test_one_description_call_per_figure(agentic_env, fixtures):
    cfg, agentic, embeddings, index, _ = agentic_env
    llm = CountingLLM()
    document = register_document(fixtures["figure"], cfg)
    final = _invoke(
        _context(cfg, agentic, llm, embeddings, index),
        document,
        fixtures["figure"],
    )
    assert final["final_status"] == "indexed"
    description_calls = [
        prompt for prompt in llm.prompts if "FIGURE_DESCRIPTION" in prompt
    ]
    assert len(description_calls) == len(final["figures"])


def test_failure_after_index_leaves_no_vectors(
    agentic_env, fixtures, monkeypatch, test_db_url
):
    cfg, agentic, embeddings, index, llm = agentic_env
    document = register_document(fixtures["native"], cfg)

    original = index.index_document

    def boom(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("forced failure after indexing")

    monkeypatch.setattr(index, "index_document", boom)
    final = _invoke(
        _context(cfg, agentic, llm, embeddings, index),
        document,
        fixtures["native"],
    )
    assert final["final_status"] == "error"
    assert index.count("chunks") == 0
    assert index.count("figures") == 0
    with psycopg.connect(test_db_url) as conn:
        status = conn.execute(
            "SELECT status FROM documents WHERE id = %s", (document["id"],)
        ).fetchone()[0]
    assert status == "error"


def test_resume_does_not_rerun_ocr(agentic_env, fixtures, test_db_url):
    cfg, agentic, embeddings, index, llm = agentic_env
    agentic = replace(agentic, checkpointer="sqlite")
    ocr = CountingOCR("Scanned page about neural networks.")
    document = register_document(fixtures["scanned"], cfg)
    ctx = _context(cfg, agentic, llm, embeddings, index, ocr=ocr)
    config = {"configurable": {"thread_id": str(document["id"])}}

    with checkpointer_context(agentic) as saver:
        first_graph = build_graph(
            ctx, checkpointer=saver, interrupt_after=["extract_pages"]
        )
        first = first_graph.invoke(
            {
                "document_id": document["id"],
                "document": document,
                "source_path": str(fixtures["scanned"]),
            },
            config=config,
        )
        assert first.get("failed") is not True
        calls_before_resume = ocr.calls
        assert calls_before_resume >= 1

        resumed_graph = build_graph(ctx, checkpointer=saver)
        final = resumed_graph.invoke(None, config=config)

    assert final["final_status"] == "indexed"
    assert ocr.calls == calls_before_resume


def test_bounded_ocr_retry_terminates(agentic_env, fixtures):
    cfg, agentic, embeddings, index, _ = agentic_env
    agentic = replace(agentic, llm_routing=True, max_retries=1)
    llm = UnreadableLLM()
    extraction_ocr = CountingOCR("ab1 cd2 ef3 12 34 56")
    retry_ocr = CountingOCR("Readable text after OCR retry.")
    document = register_document(fixtures["scanned"], cfg)

    final = _invoke(
        _context(
            cfg,
            agentic,
            llm,
            embeddings,
            index,
            ocr=extraction_ocr,
            retry=retry_ocr,
        ),
        document,
        fixtures["scanned"],
    )
    assert final["final_status"] == "indexed"
    assert llm.ocr_checks == 1
    assert retry_ocr.calls == 1


def test_routing_off_makes_no_routing_llm_calls(agentic_env, fixtures):
    cfg, agentic, embeddings, index, _ = agentic_env
    llm = CountingLLM()
    document = register_document(fixtures["scanned"], cfg)
    _invoke(
        _context(
            cfg,
            agentic,
            llm,
            embeddings,
            index,
            ocr=_fake_ocr,
        ),
        document,
        fixtures["scanned"],
    )
    routing_markers = ("AGENTIC_OCR_CHECK", "AGENTIC_METADATA_CHECK")
    assert not any(
        marker in prompt for prompt in llm.prompts for marker in routing_markers
    )
