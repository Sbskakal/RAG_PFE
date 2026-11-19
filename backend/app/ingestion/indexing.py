"""Chroma vector indexing for ingested document chunks and figures.

Two persistent collections are maintained:

* ``chunks``  - one vector per :class:`~app.ingestion.types.Chunk`
* ``figures`` - one vector per :class:`~app.ingestion.types.FigureInfo`

Vector ids are deterministic (``<document_id>:c:<chunk_index>`` and
``<document_id>:f:<figure_index>``), which makes re-ingestion idempotent.  All
metadata written to Chroma is flattened: lists become comma separated strings
and ``None`` values are dropped, because Chroma only accepts scalar metadata.
"""

from __future__ import annotations

import math
from typing import Any

import chromadb

from ..config import Settings, settings
from .embeddings import EmbeddingProvider, get_embeddings
from .types import Chunk, FigureInfo

CHUNK_COLLECTION = "chunks"
FIGURE_COLLECTION = "figures"

# Chroma metadata values live in SQLite; keep long text fields bounded.
_META_MAX_CHARS = 4000


# ---------------------------------------------------------------------------
# Metadata helpers
# ---------------------------------------------------------------------------


def _coerce_scalar(value: Any) -> Any:
    """Unwrap numpy scalars so Chroma accepts them."""
    if isinstance(value, (str, bytes)):
        return value
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return value.item()
        except Exception:  # pragma: no cover - exotic scalar types
            return value
    return value


def _join_values(value: Any) -> str:
    return ", ".join(str(item) for item in value if item is not None)


def sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Return metadata containing only Chroma-supported scalar values.

    Lists/tuples/sets become comma separated strings, ``None`` entries are
    omitted, numpy scalars are unwrapped, booleans are preserved as booleans,
    non-finite floats are dropped and long strings are truncated.
    """
    if not metadata:
        return {}

    cleaned: dict[str, Any] = {}
    for raw_key, raw_value in metadata.items():
        key = str(raw_key)
        value = _coerce_scalar(raw_value)

        if value is None:
            continue
        if isinstance(value, bool):
            cleaned[key] = value
            continue
        if isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                continue
            cleaned[key] = value
            continue
        if isinstance(value, (list, tuple, set, frozenset)):
            cleaned[key] = _join_values(value)[:_META_MAX_CHARS]
            continue
        if isinstance(value, dict):
            cleaned[key] = str(value)[:_META_MAX_CHARS]
            continue
        cleaned[key] = str(value)[:_META_MAX_CHARS]
    return cleaned


def _document_id_value(document: dict[str, Any]) -> Any:
    """Return the document id as stored in PostgreSQL (keep int/str type)."""
    for key in ("document_id", "id", "doc_id"):
        value = _coerce_scalar(document.get(key))
        if value is not None and value != "":
            if isinstance(value, (list, tuple, set, dict)):
                return str(value)
            return value
    raise ValueError(
        "document must contain a non-empty 'document_id' (or 'id') field"
    )


def _document_base_metadata(document: dict[str, Any]) -> dict[str, Any]:
    """Fields copied onto every chunk and figure of a document."""
    return {
        # The PostgreSQL table calls this column ``name``; accept both.
        "title": document.get("title") or document.get("name") or "",
        "author": document.get("author") or "",
        "year": document.get("year") if document.get("year") is not None else "",
        "filiere": document.get("filiere") or "",
        "encadrant": document.get("encadrant") or "",
        "company": document.get("company") or "",
        "keywords": document.get("keywords") or "",
    }


def _format_bbox(bbox: Any) -> str:
    if not bbox:
        return ""
    try:
        return ",".join(str(float(value)) for value in bbox)
    except (TypeError, ValueError):
        return ",".join(str(value) for value in bbox)


def _figure_document(figure: FigureInfo) -> str:
    caption = (figure.caption or "").strip()
    description = (figure.description or "").strip()
    if caption and description:
        return f"{caption}\n{description}"
    return caption or description


# ---------------------------------------------------------------------------
# Chroma index
# ---------------------------------------------------------------------------


class ChromaIndex:
    """Thin, explicit wrapper around the two Chroma collections."""

    def __init__(
        self,
        cfg: Settings = settings,
        embeddings: EmbeddingProvider | None = None,
        client: chromadb.ClientAPI | None = None,
        collection_suffix: str = "",
    ) -> None:
        self.cfg = cfg
        self.embeddings = embeddings if embeddings is not None else get_embeddings(cfg)
        self.collection_suffix = collection_suffix

        if client is None:
            self.cfg.chroma_dir.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(
                path=str(self.cfg.chroma_dir),
                settings=chromadb.Settings(anonymized_telemetry=False),
            )
        self.client = client

        self.chunks = self._get_or_create_collection(
            f"{CHUNK_COLLECTION}{collection_suffix}"
        )
        self.figures = self._get_or_create_collection(
            f"{FIGURE_COLLECTION}{collection_suffix}"
        )

    # -- collections --------------------------------------------------------

    def _get_or_create_collection(self, name: str):
        metadata = {
            "hnsw:space": "cosine",
            "embedding_model": self.embeddings.name,
        }
        collection = self.client.get_or_create_collection(
            name=name, metadata=metadata
        )

        # ``get_or_create_collection`` ignores metadata for an existing
        # collection, so reconcile the embedding model explicitly.  Chroma
        # forbids putting ``hnsw:space`` in a modify() payload, hence we strip
        # it (the distance function is already fixed in the configuration).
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

    def _resolve_collection(self, collection):
        if isinstance(collection, str):
            if collection.strip().lower() in {"figures", "figure"}:
                return self.figures
            return self.chunks
        return collection

    # -- encoding -----------------------------------------------------------

    def _encode_in_batches(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        batch_size = max(1, int(self.cfg.embedding_batch_size or 1))
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            vectors.extend(
                self.embeddings.encode(texts[start : start + batch_size])
            )
        if len(vectors) != len(texts):
            raise RuntimeError(
                "Embedding provider returned a different number of vectors "
                f"({len(vectors)}) than inputs ({len(texts)})"
            )
        return vectors

    # -- writes -------------------------------------------------------------

    def index_document(
        self,
        document: dict[str, Any],
        chunks: list[Chunk],
        figures: list[FigureInfo],
    ) -> dict[str, int | str]:
        """Index (or re-index) one document and return entity counts.

        Existing vectors for ``document_id`` are removed first, so calling this
        function twice never creates duplicates.
        """
        doc_id_value = _document_id_value(document)
        doc_id = str(doc_id_value)
        self.delete_document(doc_id_value)

        base = _document_base_metadata(document)
        chunk_validated = bool(document.get("validated", False))

        chunk_ids: list[str] = []
        chunk_texts: list[str] = []
        chunk_metadatas: list[dict[str, Any]] = []

        for chunk in chunks:
            chunk_ids.append(f"{doc_id}:c:{chunk.index}")
            chunk_texts.append(chunk.text or "")
            chunk_metadatas.append(
                sanitize_metadata(
                    {
                        "document_id": doc_id_value,
                        "chunk_index": int(chunk.index),
                        "page": int(chunk.page),
                        "section": chunk.section or "",
                        **base,
                        "validated": chunk_validated,
                    }
                )
            )

        if len(set(chunk_ids)) != len(chunk_ids):
            raise ValueError(
                f"Duplicate chunk index values for document {doc_id!r}"
            )

        figure_ids: list[str] = []
        figure_texts: list[str] = []
        figure_metadatas: list[dict[str, Any]] = []

        for figure_index, figure in enumerate(figures, start=1):
            figure_ids.append(f"{doc_id}:f:{figure_index}")
            figure_texts.append(_figure_document(figure))
            figure_metadatas.append(
                sanitize_metadata(
                    {
                        "document_id": doc_id_value,
                        "figure_index": figure_index,
                        "page": int(figure.page),
                        "bbox": _format_bbox(figure.bbox),
                        "kind": figure.kind or "",
                        "caption": (figure.caption or "")[:_META_MAX_CHARS],
                        "description": (
                            figure.description or ""
                        )[:_META_MAX_CHARS],
                        **base,
                        "validated": bool(figure.validated),
                        "description_validated": bool(
                            figure.description_validated
                        ),
                    }
                )
            )

        chunk_embeddings = self._encode_in_batches(chunk_texts)
        figure_embeddings = self._encode_in_batches(figure_texts)

        if chunk_ids:
            self.chunks.upsert(
                ids=chunk_ids,
                embeddings=chunk_embeddings,
                metadatas=chunk_metadatas,
                documents=chunk_texts,
            )
        if figure_ids:
            self.figures.upsert(
                ids=figure_ids,
                embeddings=figure_embeddings,
                metadatas=figure_metadatas,
                documents=figure_texts,
            )

        return {
            "document_id": doc_id_value,
            "chunks": len(chunk_ids),
            "figures": len(figure_ids),
        }

    def delete_document(self, document_id: str | int) -> None:
        """Remove every chunk and figure vector belonging to a document."""
        doc_id = _coerce_scalar(document_id)
        self.chunks.delete(where={"document_id": doc_id})
        self.figures.delete(where={"document_id": doc_id})

    def update_metadata(
        self, document_id: str | int, fields: dict[str, Any]
    ) -> int:
        """Merge sanitized ``fields`` into every chunk/figure of a document.

        Persisting the same change in PostgreSQL is the caller's
        responsibility.  Returns the number of updated vectors.
        """
        doc_id = _coerce_scalar(document_id)
        clean = sanitize_metadata(fields or {})
        # Never allow a metadata patch to move vectors between documents.
        clean.pop("document_id", None)
        if not clean:
            return 0

        updated = 0
        for collection in (self.chunks, self.figures):
            result = collection.get(
                where={"document_id": doc_id}, include=["metadatas"]
            )
            ids = list(result.get("ids") or [])
            if not ids:
                continue
            metadatas = []
            for metadata in result.get("metadatas") or []:
                merged = dict(metadata or {})
                merged.update(clean)
                merged["document_id"] = doc_id
                metadatas.append(sanitize_metadata(merged))
            collection.update(ids=ids, metadatas=metadatas)
            updated += len(ids)
        return updated

    # -- reads --------------------------------------------------------------

    def query_chunks(
        self, query: str, n_results: int = 5
    ) -> dict[str, Any]:
        """Return the raw Chroma query result for the chunks collection."""
        query_embedding = self.embeddings.encode([query])[0]
        return self.chunks.query(
            query_embeddings=[query_embedding],
            n_results=int(n_results),
            include=["documents", "metadatas", "distances"],
        )

    def count(self, collection="chunks") -> int:
        return int(self._resolve_collection(collection).count())

    def _all(self, collection) -> dict[str, Any]:
        return collection.get(include=["documents", "metadatas"])

    def all_chunks(self) -> dict[str, Any]:
        return self._all(self.chunks)

    def all_figures(self) -> dict[str, Any]:
        return self._all(self.figures)

    def get_metadatas(self, document_id: str | int) -> dict[str, list[dict]]:
        doc_id = _coerce_scalar(document_id)
        chunk_result = self.chunks.get(
            where={"document_id": doc_id}, include=["metadatas"]
        )
        figure_result = self.figures.get(
            where={"document_id": doc_id}, include=["metadatas"]
        )
        return {
            "chunks": list(chunk_result.get("metadatas") or []),
            "figures": list(figure_result.get("metadatas") or []),
        }
