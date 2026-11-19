"""Task entry points for the ingestion pipeline.

The proof of concept runs synchronously through the CLI. These plain functions
are the boundary a Celery worker can call later; Celery is intentionally not a
dependency of the POC. Retries with backoff belong here once a broker is
configured (only for transient LLM errors).
"""

from __future__ import annotations

from ..config import Settings, settings
from .pipeline import process_document, reindex_document


def run_ingestion(document_id: int, cfg: Settings = settings, **kwargs):
    """Synchronous task body used by the CLI and API background tasks."""
    return process_document(document_id, cfg, **kwargs)


def run_reindex(document_id: int, cfg: Settings = settings, **kwargs):
    return reindex_document(document_id, cfg, **kwargs)
