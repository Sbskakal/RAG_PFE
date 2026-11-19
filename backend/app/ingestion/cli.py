"""Command line entry point for the ingestion POC.

Run from the backend directory:

    python -m app.ingestion.cli ingest path/to/report.pdf
    python -m app.ingestion.cli ingest path/to/folder
    python -m app.ingestion.cli reindex 12
    python -m app.ingestion.cli delete 12
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path

from ..config import settings
from .pipeline import (
    DuplicateDocumentError,
    delete_document,
    ingest_path,
    process_document,
    register_document,
    reindex_document,
)


def _configure(args) -> None:
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )


def _settings_from_args(args):
    changes = {}
    if args.embedding_provider:
        changes["embedding_provider"] = args.embedding_provider
    if args.llm_provider:
        changes["llm_provider"] = args.llm_provider
    if args.ocr_langs:
        changes["ocr_langs"] = args.ocr_langs
    if args.database_url:
        changes["database_url"] = args.database_url
    if args.max_upload_mb:
        changes["max_upload_mb"] = args.max_upload_mb
    return replace(settings, **changes)


def _print_result(result) -> None:
    print(
        json.dumps(
            {
                "document_id": result.document_id,
                "status": result.status,
                "name": result.name,
                "chunks": result.chunks,
                "figures": result.figures,
                "error": result.error,
                "detail": result.detail,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_ingest(args, cfg) -> int:
    target = Path(args.path)
    if not target.exists():
        print(f"Not found: {target}", file=sys.stderr)
        return 2

    if target.is_dir():
        results = ingest_path(
            target,
            cfg,
            ocr_func=None,
        )
        failures = 0
        for result in results:
            _print_result(result)
            if result.status in {"error", "duplicate"}:
                failures += 1
        return 1 if failures else 0

    try:
        document = register_document(
            target,
            cfg,
            author=args.author,
            year=args.year,
            filiere=args.filiere,
            encadrant=args.encadrant,
            company=args.company,
        )
    except DuplicateDocumentError as exc:
        print(str(exc), file=sys.stderr)
        return 3

    result = process_document(document["id"], cfg)
    _print_result(result)
    return 0


def cmd_reindex(args, cfg) -> int:
    result = reindex_document(args.document_id, cfg)
    _print_result(result)
    return 0


def cmd_delete(args, cfg) -> int:
    delete_document(args.document_id, cfg)
    print(f"Deleted document #{args.document_id} and its vectors.")
    return 0


def cmd_status(args, cfg) -> int:
    from ..db import connection, get_document

    with connection(cfg) as conn:
        document = get_document(conn, args.document_id)
    if document is None:
        print(f"Document #{args.document_id} not found.", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "id": document["id"],
                "name": document["name"],
                "status": document["status"],
                "status_detail": document["status_detail"],
                "file_path": document["file_path"],
                "sha256": document["sha256"],
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="University report ingestion")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--max-upload-mb", type=int, default=None)
    parser.add_argument(
        "--embedding-provider",
        choices=["sentence", "fake"],
        default=None,
        help="Use 'fake' for offline runs without downloading a model.",
    )
    parser.add_argument(
        "--llm-provider",
        choices=["deepseek", "fake", "auto"],
        default=None,
    )
    parser.add_argument("--ocr-langs", default=None)

    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest", help="Ingest a PDF or a folder of PDFs")
    ingest.add_argument("path")
    ingest.add_argument("--author", default="Auteur inconnu")
    ingest.add_argument("--year", type=int, default=None)
    ingest.add_argument("--filiere", default="GI-ILSI")
    ingest.add_argument("--encadrant", default="")
    ingest.add_argument("--company", default=None)
    ingest.set_defaults(func=cmd_ingest)

    reindex = sub.add_parser("reindex", help="Delete vectors and re-ingest a document")
    reindex.add_argument("document_id", type=int)
    reindex.set_defaults(func=cmd_reindex)

    delete = sub.add_parser("delete", help="Delete a document, its file and vectors")
    delete.add_argument("document_id", type=int)
    delete.set_defaults(func=cmd_delete)

    status = sub.add_parser("status", help="Show a document's status")
    status.add_argument("document_id", type=int)
    status.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure(args)
    cfg = _settings_from_args(args)
    try:
        return args.func(args, cfg)
    except Exception as exc:
        logging.getLogger(__name__).exception("Command failed")
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
