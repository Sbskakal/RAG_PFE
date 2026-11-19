"""End-to-end ingestion orchestration."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import psycopg

from ..config import Settings, settings
from ..db import (
    connection,
    delete_document_row,
    get_document,
    get_document_by_sha,
    set_status,
    update_document,
)
from ..llm import LLMProvider, get_llm
from .bm25_index import rebuild_bm25
from .chunking import chunk_pages
from .embeddings import EmbeddingProvider, get_embeddings
from .extract import extract_pdf
from .figures import extract_figures
from .indexing import ChromaIndex
from .metadata import propose_metadata
from .types import Chunk, FigureInfo
from .validate import ValidationError, validate_pdf_bytes

logger = logging.getLogger(__name__)

FILIERES = {
    "IATD",
    "GED",
    "CIVIL",
    "GEE",
    "GIP",
    "GI-ILSI",
    "GME",
    "GMP",
    "GMS",
    "GM-CISM",
}


class DuplicateDocumentError(Exception):
    def __init__(self, document_id: int, name: str):
        super().__init__(
            f"This PDF is already registered as document #{document_id} ({name})."
        )
        self.document_id = document_id
        self.name = name


class IngestionError(Exception):
    pass


@dataclass
class IngestResult:
    document_id: Optional[int]
    status: str
    name: str = ""
    chunks: int = 0
    figures: int = 0
    detail: dict = field(default_factory=dict)
    error: Optional[str] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_document_pdf(document: dict, cfg: Settings) -> Path:
    raw = document.get("file_path")
    if not raw:
        raise IngestionError(f"Document #{document['id']} has no file_path.")
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = cfg.pdf_dir.parent / candidate
    try:
        resolved = candidate.resolve()
        resolved.relative_to(cfg.pdf_dir)
    except (OSError, ValueError) as exc:
        raise IngestionError(f"Invalid stored PDF path: {raw}") from exc
    if not resolved.is_file():
        raise IngestionError(f"Stored PDF not found: {resolved}")
    return resolved


def _write_pdf(cfg: Settings, digest: str, data: bytes) -> str:
    cfg.ensure_directories()
    target = cfg.pdf_dir / f"{digest}.pdf"
    if not target.exists() or target.stat().st_size != len(data):
        temp = target.with_name(f"{target.name}.tmp")
        temp.write_bytes(data)
        temp.replace(target)
    return f"{cfg.pdf_dir.name}/{target.name}"


def register_document_bytes(
    data: bytes,
    filename: str,
    cfg: Settings = settings,
    *,
    name: Optional[str] = None,
    author: str = "Auteur inconnu",
    year: Optional[int] = None,
    filiere: str = "GI-ILSI",
    encadrant: str = "",
    company: Optional[str] = None,
) -> dict:
    """Validate, deduplicate and create the documents row + pdf/ file."""
    validated = validate_pdf_bytes(data, filename, cfg)

    if filiere not in FILIERES:
        raise IngestionError(f"Invalid filiere: {filiere}")
    if year is None:
        year = datetime.now(timezone.utc).year

    with connection(cfg) as conn:
        duplicate = get_document_by_sha(conn, validated.sha256)
        if duplicate is not None:
            raise DuplicateDocumentError(duplicate["id"], duplicate["name"])

        file_path = _write_pdf(cfg, validated.sha256, data)

        try:
            row = conn.execute(
                """
                INSERT INTO documents
                    (name, filiere, encadrant, author, year, company, status,
                     file_path, file_name, file_size, sha256)
                VALUES (%s, %s::filiere_enum, %s, %s, %s, %s,
                        'waiting', %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    name or Path(filename).stem or "Untitled",
                    filiere,
                    encadrant,
                    author,
                    year,
                    company,
                    file_path,
                    Path(filename).name,
                    validated.size,
                    validated.sha256,
                ),
            ).fetchone()
        except psycopg.errors.UniqueViolation:
            conn.rollback()
            existing = get_document_by_sha(conn, validated.sha256)
            if existing is not None:
                raise DuplicateDocumentError(existing["id"], existing["name"])
            raise

    return row


def register_document(
    pdf_path: str | Path,
    cfg: Settings = settings,
    **kwargs,
) -> dict:
    path = Path(pdf_path)
    return register_document_bytes(path.read_bytes(), path.name, cfg, **kwargs)


def process_document(
    document_id: int,
    cfg: Settings = settings,
    *,
    llm: Optional[LLMProvider] = None,
    embeddings: Optional[EmbeddingProvider] = None,
    index: Optional[ChromaIndex] = None,
    ocr_func: Optional[Callable] = None,
) -> IngestResult:
    """Run the full pipeline and set status waiting -> running -> indexed/error."""
    stage = "fetch"
    index = index
    try:
        with connection(cfg) as conn:
            document = get_document(conn, document_id)
        if document is None:
            raise IngestionError(f"Document #{document_id} not found.")

        with connection(cfg) as conn:
            set_status(
                conn,
                document_id,
                "running",
                {"stage": "starting", "started_at": _now_iso()},
            )

        llm = llm or get_llm(cfg)
        embeddings = embeddings or get_embeddings(cfg)
        index = index or ChromaIndex(cfg, embeddings)
        pdf_path = _resolve_document_pdf(document, cfg)

        stage = "extract"
        extraction = extract_pdf(str(pdf_path), cfg, ocr_func=ocr_func)

        stage = "figures"
        figures = extract_figures(str(pdf_path), extraction.pages, cfg, llm)

        stage = "metadata"
        proposal = propose_metadata(
            extraction.pages,
            document.get("file_name") or pdf_path.name,
            llm,
            cfg,
            existing=document,
        )
        keywords = proposal.get("keywords") or []
        if isinstance(keywords, str):
            keywords = [part.strip() for part in keywords.split(",") if part.strip()]
        metadata_fields = {
            "name": proposal.get("title") or document["name"],
            "author": proposal.get("author") or document.get("author") or "",
            "year": proposal.get("year") or document.get("year"),
            "filiere": proposal.get("filiere")
            if proposal.get("filiere") in FILIERES
            else document.get("filiere", "GI-ILSI"),
            "encadrant": proposal.get("encadrant")
            or document.get("encadrant")
            or "",
            "company": proposal.get("company") or document.get("company"),
            "keywords": ", ".join(keywords),
        }
        with connection(cfg) as conn:
            update_document(conn, document_id, metadata_fields)
        with connection(cfg) as conn:
            document = get_document(conn, document_id)

        stage = "chunk"
        chunks = chunk_pages(extraction.pages, cfg)

        stage = "index"
        counts = index.index_document(document, chunks, figures)
        rebuild_bm25(index, cfg)

        detail = {
            "stage": "done",
            "pages": extraction.page_count,
            "chunks": counts.get("chunks", len(chunks)),
            "figures": counts.get("figures", len(figures)),
            "ocr_pages": extraction.ocr_pages,
            "failed_pages": extraction.failed_pages,
            "finished_at": _now_iso(),
        }
        with connection(cfg) as conn:
            set_status(conn, document_id, "indexed", detail)

        return IngestResult(
            document_id=document_id,
            status="indexed",
            name=document["name"],
            chunks=detail["chunks"],
            figures=detail["figures"],
            detail=detail,
        )

    except DuplicateDocumentError:
        raise
    except Exception as exc:
        logger.exception("Ingestion failed for document %s at stage %s", document_id, stage)
        try:
            if index is not None:
                index.delete_document(document_id)
                rebuild_bm25(index, cfg)
        except Exception:
            logger.exception("Failed to clean up vectors for document %s", document_id)
        try:
            with connection(cfg) as conn:
                set_status(
                    conn,
                    document_id,
                    "error",
                    {"stage": stage, "error": str(exc), "failed_at": _now_iso()},
                )
        except Exception:
            logger.exception("Failed to set error status for document %s", document_id)
        raise IngestionError(
            f"Ingestion failed at stage '{stage}': {exc}"
        ) from exc


def reindex_document(
    document_id: int,
    cfg: Settings = settings,
    **kwargs,
) -> IngestResult:
    embeddings = kwargs.pop("embeddings", None) or get_embeddings(cfg)
    index = kwargs.pop("index", None) or ChromaIndex(cfg, embeddings)
    index.delete_document(document_id)
    with connection(cfg) as conn:
        set_status(conn, document_id, "waiting", {"stage": "reindex"})
    return process_document(
        document_id, cfg, embeddings=embeddings, index=index, **kwargs
    )


def delete_document(
    document_id: int,
    cfg: Settings = settings,
    *,
    index: Optional[ChromaIndex] = None,
) -> None:
    with connection(cfg) as conn:
        document = get_document(conn, document_id)
    if document is None:
        raise IngestionError(f"Document #{document_id} not found.")

    if index is None:
        index = ChromaIndex(cfg, get_embeddings(cfg))
    index.delete_document(document_id)
    rebuild_bm25(index, cfg)

    with connection(cfg) as conn:
        delete_document_row(conn, document_id)

    file_path = document.get("file_path")
    if file_path:
        candidate = Path(file_path)
        if not candidate.is_absolute():
            candidate = cfg.pdf_dir.parent / candidate
        try:
            resolved = candidate.resolve()
            resolved.relative_to(cfg.pdf_dir)
            resolved.unlink(missing_ok=True)
        except (OSError, ValueError):
            logger.warning("Refusing to delete file outside pdf dir: %s", file_path)


def update_document_metadata(
    document_id: int,
    fields: dict,
    cfg: Settings = settings,
    *,
    index: Optional[ChromaIndex] = None,
) -> dict:
    allowed = {
        "name",
        "author",
        "year",
        "filiere",
        "encadrant",
        "company",
        "keywords",
        "validated",
    }
    cleaned = {key: value for key, value in fields.items() if key in allowed}
    if isinstance(cleaned.get("keywords"), list):
        cleaned["keywords"] = ", ".join(cleaned["keywords"])

    with connection(cfg) as conn:
        update_document(conn, document_id, cleaned)
        document = get_document(conn, document_id)
    if document is None:
        raise IngestionError(f"Document #{document_id} not found.")

    if index is None:
        index = ChromaIndex(cfg, get_embeddings(cfg))
    chroma_fields = dict(cleaned)
    if "name" in chroma_fields:
        chroma_fields["title"] = chroma_fields.pop("name")
    index.update_metadata(document_id, chroma_fields)
    rebuild_bm25(index, cfg)
    return document


def ingest_path(
    path: str | Path,
    cfg: Settings = settings,
    **kwargs,
) -> list[IngestResult]:
    target = Path(path)
    pdfs = [target] if target.is_file() else sorted(target.rglob("*.pdf"))
    results: list[IngestResult] = []

    llm = kwargs.pop("llm", None) or get_llm(cfg)
    embeddings = kwargs.pop("embeddings", None) or get_embeddings(cfg)
    index = kwargs.pop("index", None) or ChromaIndex(cfg, embeddings)

    for pdf in pdfs:
        document = None
        try:
            document = register_document(pdf, cfg)
            results.append(
                process_document(
                    document["id"],
                    cfg,
                    llm=llm,
                    embeddings=embeddings,
                    index=index,
                    **kwargs,
                )
            )
        except DuplicateDocumentError as exc:
            results.append(
                IngestResult(
                    document_id=exc.document_id,
                    status="duplicate",
                    name=exc.name,
                    error=str(exc),
                )
            )
        except Exception as exc:
            results.append(
                IngestResult(
                    document_id=document["id"] if document else None,
                    status="error",
                    name=pdf.name,
                    error=str(exc),
                )
            )
    return results
