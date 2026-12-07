"""Chroma vector store used for retrieval and document cleanup."""

from __future__ import annotations

import threading
from typing import Any, Optional

import chromadb

from ..config import Settings, settings
from .embeddings import EmbeddingProvider, get_embeddings

CHUNK_COLLECTION = "chunks"
_META_MAX_CHARS = 4000


def _coerce_scalar(value: Any) -> Any:
    """Unwrap numpy scalars so Chroma accepts them."""
    if hasattr(value, "item"):
        return value.item()
    return value


def sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Return metadata containing only Chroma-supported scalar values."""
    clean: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        value = _coerce_scalar(value)
        if value is None:
            continue
        if isinstance(value, (list, tuple, set)):
            value = ", ".join(str(item) for item in value)
        elif isinstance(value, dict):
            continue
        elif not isinstance(value, (str, int, float, bool)):
            value = str(value)
        if isinstance(value, str):
            value = value[:_META_MAX_CHARS]
        clean[str(key)] = value
    return clean


class ChromaIndex:
    """Thin wrapper around the single ``chunks`` collection."""

    def __init__(
        self,
        cfg: Settings = settings,
        embeddings: Optional[EmbeddingProvider] = None,
        client: chromadb.ClientAPI | None = None,
    ) -> None:
        self.cfg = cfg
        self.embeddings = embeddings if embeddings is not None else get_embeddings(cfg)

        if client is None:
            cfg.chroma_dir.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(
                path=str(cfg.chroma_dir),
                settings=chromadb.Settings(anonymized_telemetry=False),
            )
        self.client = client
        self.chunks = self._get_or_create_collection(CHUNK_COLLECTION)

    def _get_or_create_collection(self, name: str):
        metadata = {
            "hnsw:space": "cosine",
            "embedding_model": self.embeddings.name,
        }
        collection = self.client.get_or_create_collection(
            name=name, metadata=metadata
        )

        # Reconcile the model when the collection already exists. Chroma
        # forbids modifying ``hnsw:space``, so strip it from the payload.
        current = dict(collection.metadata or {})
        if current.get("embedding_model") != self.embeddings.name:
            updated = {
                key: value
                for key, value in current.items()
                if key != "hnsw:space"
            }
            updated["embedding_model"] = self.embeddings.name
            collection.modify(metadata=updated)
        return collection

    def _ids_for_document(self, document_id: int | str) -> list[str]:
        """Return ids for both int and str spellings of ``document_id``."""
        ids: list[str] = []
        for value in (document_id, str(document_id)):
            try:
                ids.extend(self.chunks.get(where={"document_id": value})["ids"])
            except Exception:
                continue
        return list(dict.fromkeys(ids))

    def query_chunks(self, query: str, n_results: int = 5) -> dict[str, Any]:
        query_embedding = self.embeddings.encode([query])[0]
        return self.chunks.query(
            query_embeddings=[query_embedding],
            n_results=int(n_results),
            include=["documents", "metadatas", "distances"],
        )

    def delete_document(self, document_id: int | str) -> int:
        ids = self._ids_for_document(document_id)
        if ids:
            self.chunks.delete(ids=ids)
        return len(ids)

    def update_metadata(self, document_id: int | str, fields: dict) -> int:
        """Merge ``fields`` into every chunk of a document."""
        clean = sanitize_metadata(fields)
        if not clean:
            return 0
        ids = self._ids_for_document(document_id)
        if not ids:
            return 0
        result = self.chunks.get(ids=ids, include=["metadatas"])
        metadatas = []
        for metadata in result.get("metadatas") or []:
            merged = dict(metadata or {})
            merged.update(clean)
            merged["document_id"] = _coerce_scalar(document_id)
            metadatas.append(sanitize_metadata(merged))
        self.chunks.update(ids=ids, metadatas=metadatas)
        return len(ids)


_retrieval_index: Optional[ChromaIndex] = None
_retrieval_lock = threading.Lock()


def get_retrieval_index(cfg: Settings = settings) -> ChromaIndex:
    """Process-wide cached index used by ``POST /chat``."""
    global _retrieval_index
    if _retrieval_index is None:
        with _retrieval_lock:
            if _retrieval_index is None:
                cfg.ensure_directories()
                _retrieval_index = ChromaIndex(cfg, get_embeddings(cfg))
    return _retrieval_index
