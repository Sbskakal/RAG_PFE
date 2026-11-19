"""Tests for the embedding providers (never loads a real model)."""

from __future__ import annotations

import math
import sys
import types
from dataclasses import replace

import pytest

from app.config import settings
from app.ingestion.embeddings import (
    EmbeddingProvider,
    FakeEmbeddings,
    SentenceTransformerEmbeddings,
    get_embeddings,
)


def _norm(vector: list[float]) -> float:
    return math.sqrt(sum(value * value for value in vector))


def test_fake_embeddings_are_deterministic_and_normalized():
    provider = FakeEmbeddings(dim=32)
    first = provider.encode(["hello world"])[0]
    second = provider.encode(["hello world"])[0]

    assert first == second
    assert len(first) == 32
    assert all(isinstance(value, float) for value in first)
    assert _norm(first) == pytest.approx(1.0)


def test_fake_embeddings_differ_for_different_text():
    provider = FakeEmbeddings(dim=32)
    a = provider.encode(["machine translation transformer"])[0]
    b = provider.encode(["cooking recipes with tomatoes"])[0]
    assert a != b


def test_fake_embeddings_are_stable_across_instances():
    one = FakeEmbeddings(dim=16).encode(["same text"])
    two = FakeEmbeddings(dim=16).encode(["same text"])
    assert one == two


def test_fake_embeddings_handle_empty_inputs():
    provider = FakeEmbeddings(dim=8)
    assert provider.encode([]) == []
    vector = provider.encode([""])[0]
    assert len(vector) == 8
    assert _norm(vector) == pytest.approx(1.0)


def test_provider_matches_protocol():
    provider = FakeEmbeddings()
    assert isinstance(provider, EmbeddingProvider)
    assert provider.name == "fake-64"


def test_get_embeddings_returns_fake_provider_from_config():
    cfg = replace(settings, embedding_provider="fake")
    provider = get_embeddings(cfg)
    assert isinstance(provider, FakeEmbeddings)
    assert provider.encode(["x"]) == provider.encode(["x"])


def test_get_embeddings_default_selects_sentence_provider_lazily():
    cfg = replace(
        settings,
        embedding_provider="sentence",
        embedding_model="test/model-not-downloaded",
        embedding_device="cpu",
        embedding_batch_size=8,
    )
    provider = get_embeddings(cfg)
    assert isinstance(provider, SentenceTransformerEmbeddings)
    assert provider.name == "test/model-not-downloaded"
    assert provider._model is None  # constructing must not load anything
    # Empty input short-circuits before the lazy load.
    assert provider.encode([]) == []
    assert provider._model is None


def test_sentence_provider_wraps_load_failures(monkeypatch):
    class BoomModel:
        def __init__(self, *args, **kwargs):
            raise OSError("model unavailable")

    fake_module = types.ModuleType("sentence_transformers")
    fake_module.SentenceTransformer = BoomModel
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)

    provider = SentenceTransformerEmbeddings("missing/model", "cpu", 4)
    with pytest.raises(RuntimeError, match="Failed to load embedding model"):
        provider.encode(["hello"])
