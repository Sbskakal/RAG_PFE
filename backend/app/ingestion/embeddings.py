"""Embedding providers used by the RAG ingestion pipeline.

The pipeline never creates vectors implicitly: every call to Chroma receives
explicit embeddings produced by one of the providers below.  Keeping the
providers behind a tiny protocol makes it possible to run the whole ingestion
and retrieval path with a deterministic, dependency-free fake in tests.

The sentence-transformers import is intentionally lazy: importing this module
must stay cheap and must never download a model.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol, runtime_checkable

from ..config import Settings, settings

# Unicode-aware tokenizer, also used indirectly by the fake provider.
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Minimal contract shared by all embedding implementations."""

    name: str

    def encode(self, texts: list[str]) -> list[list[float]]:
        """Return one dense vector per input text, in the same order."""
        ...


def _stable_hash(token: str, salt: str) -> int:
    """Return a process-stable 64 bit hash (Python's ``hash`` is randomized)."""
    digest = hashlib.blake2b(
        f"{salt}:{token}".encode("utf-8"), digest_size=8
    ).digest()
    return int.from_bytes(digest, "big")


class FakeEmbeddings:
    """Deterministic hashing embeddings for tests and offline development.

    Features are derived from lowercased word tokens and character trigrams,
    hashed into ``dim`` buckets with a sign.  The result is L2-normalized so it
    behaves sensibly with Chroma's cosine space.  No randomness and no Python
    ``hash()`` are involved, therefore the same text always yields the exact
    same vector, in this process and in any other.
    """

    def __init__(self, dim: int = 64) -> None:
        if dim <= 0:
            raise ValueError("FakeEmbeddings dimension must be positive")
        self.dim = int(dim)
        self.name = f"fake-{self.dim}"

    def _encode_one(self, text: str) -> list[float]:
        normalized = (text or "").lower()
        tokens = _TOKEN_RE.findall(normalized)
        # Character trigrams add discrimination for short or partially
        # overlapping texts; tokens capture whole-word overlap.
        trigrams = [
            normalized[i : i + 3] for i in range(max(0, len(normalized) - 2))
        ]
        features = tokens + trigrams
        if not features:
            features = ["<empty>"]

        vector = [0.0] * self.dim
        for feature in features:
            raw = _stable_hash(feature, "feature")
            index = raw % self.dim
            sign = 1.0 if (raw >> 63) & 1 else -1.0
            vector[index] += sign

        # A whole-text signature keeps distinct texts distinct even when their
        # token/trigram bags collide.
        raw = _stable_hash(normalized, "text")
        vector[raw % self.dim] += 2.0 * (1.0 if (raw >> 63) & 1 else -1.0)

        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:  # Defensive: cannot happen with the signature above.
            return vector
        return [value / norm for value in vector]

    def encode(self, texts: list[str]) -> list[list[float]]:
        return [self._encode_one(text) for text in texts]


class SentenceTransformerEmbeddings:
    """Sentence-transformers backend with lazy model loading.

    Model construction is deferred until the first non-empty ``encode`` call,
    so importing/creating this provider never touches the network or disk model
    cache.  Loading failures are surfaced as a clear ``RuntimeError``.
    """

    def __init__(
        self,
        model_name: str,
        device: str = "cpu",
        batch_size: int = 32,
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.batch_size = max(1, int(batch_size))
        self.name = model_name
        self._model = None

    def _load(self):
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import SentenceTransformer
        except Exception as exc:  # pragma: no cover - depends on environment
            raise RuntimeError(
                "sentence-transformers is not installed or could not be "
                f"imported; cannot load embedding model {self.model_name!r}: "
                f"{exc}"
            ) from exc

        try:
            self._model = SentenceTransformer(self.model_name, device=self.device)
        except Exception as exc:  # pragma: no cover - depends on environment
            raise RuntimeError(
                f"Failed to load embedding model {self.model_name!r} on "
                f"device {self.device!r}: {exc}"
            ) from exc
        return self._model

    def encode(self, texts: list[str]) -> list[list[float]]:
        texts = list(texts)
        if not texts:
            return []
        model = self._load()
        try:
            vectors = model.encode(
                texts,
                batch_size=self.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        except Exception as exc:  # pragma: no cover - depends on environment
            raise RuntimeError(
                f"Failed to encode texts with embedding model "
                f"{self.model_name!r}: {exc}"
            ) from exc
        return [[float(value) for value in row] for row in vectors]


def get_embeddings(cfg: Settings = settings) -> EmbeddingProvider:
    """Build the provider selected by ``cfg.embedding_provider``.

    ``"fake"`` (also ``"hash"``/``"test"``) selects the deterministic provider;
    every other value, including the default ``"sentence"``, selects
    sentence-transformers.  The real model is only loaded on first use.
    """
    provider = (cfg.embedding_provider or "").strip().lower()
    if provider in {"fake", "hash", "hashing", "test"}:
        return FakeEmbeddings()
    return SentenceTransformerEmbeddings(
        model_name=cfg.embedding_model,
        device=cfg.embedding_device,
        batch_size=cfg.embedding_batch_size,
    )
