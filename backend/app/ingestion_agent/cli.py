"""CLI for the isolated agentic ingestion graph.

Run from the backend directory:

    python -m app.ingestion_agent.cli ingest path/to/report.pdf
    python -m app.ingestion_agent.cli --resume 12
    python -m app.ingestion_agent.cli --show-graph
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import chromadb

from ..config import settings
from ..db import connection, get_document
from ..ingestion.embeddings import FakeEmbeddings
from ..ingestion.indexing import ChromaIndex
from ..ingestion.pipeline import (
    DuplicateDocumentError,
    register_document,
)
from ..ingestion.validate import ValidationError
from ..llm import FakeLLM
from .checkpoints import checkpointer_context
from .graph import build_context, build_graph, draw_mermaid
from .nodes import AgenticContext
from .settings import AgenticSettings

PROJECT_DIR = Path(__file__).resolve().parents[3]
GRAPH_PATH = PROJECT_DIR / "docs" / "ingestion_agent_graph.mmd"


def _summary(state: dict) -> dict:
    counts = state.get("indexed_counts") or {}
    return {
        "document_id": state.get("document_id"),
        "status": state.get("final_status"),
        "chunks": counts.get("chunks", len(state.get("chunks", []))),
        "figures": counts.get("figures", len(state.get("figures", []))),
        "duplicate": state.get("duplicate", False),
        "errors": state.get("errors", []),
        "warnings": state.get("warnings", []),
        "timings": state.get("timings", {}),
    }


def _print_summary(state: dict) -> None:
    print(json.dumps(_summary(state), indent=2, ensure_ascii=False))


def _paths(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    return sorted(target.rglob("*.pdf"))


def cmd_ingest(args, agentic: AgenticSettings) -> int:
    target = Path(args.path)
    if not target.exists():
        print(f"Not found: {target}", file=sys.stderr)
        return 2

    context = build_context(agentic)
    failures = 0
    with checkpointer_context(agentic) as saver:
        graph = build_graph(context, checkpointer=saver)
        for pdf in _paths(target):
            try:
                document = register_document(pdf, agentic.base)
            except DuplicateDocumentError as exc:
                print(str(exc), file=sys.stderr)
                failures += 1
                continue
            except ValidationError as exc:
                print(f"{pdf}: {exc}", file=sys.stderr)
                failures += 1
                continue

            initial = {
                "document_id": document["id"],
                "document": document,
                "source_path": str(pdf),
            }
            config = {
                "configurable": {"thread_id": str(document["id"])}
            }
            try:
                final = graph.invoke(initial, config=config)
            except Exception as exc:
                print(f"Graph failed for document #{document['id']}: {exc}", file=sys.stderr)
                failures += 1
                continue
            _print_summary(final)
            if final.get("final_status") != "indexed":
                failures += 1
    return 1 if failures else 0


def cmd_resume(args, agentic: AgenticSettings) -> int:
    with connection(agentic.base) as conn:
        document = get_document(conn, args.resume)
    if document is None:
        print(f"Document #{args.resume} not found.", file=sys.stderr)
        return 1

    context = build_context(agentic)
    config = {"configurable": {"thread_id": str(args.resume)}}
    with checkpointer_context(agentic) as saver:
        graph = build_graph(context, checkpointer=saver)
        try:
            final = graph.invoke(None, config=config)
        except Exception as exc:
            print(f"Resume failed: {exc}", file=sys.stderr)
            return 1
    _print_summary(final)
    return 0 if final.get("final_status") == "indexed" else 1


def cmd_show_graph(agentic: AgenticSettings) -> int:
    # Graph shapes do not need the real model; use fakes and an ephemeral Chroma.
    embeddings = FakeEmbeddings()
    index = ChromaIndex(
        agentic.base,
        embeddings,
        client=chromadb.EphemeralClient(
            settings=chromadb.Settings(anonymized_telemetry=False)
        ),
        collection_suffix=agentic.collection_suffix,
    )
    context = AgenticContext(
        cfg=agentic.base,
        agentic=agentic,
        llm=FakeLLM(),
        embeddings=embeddings,
        index=index,
    )
    graph = build_graph(context)
    mermaid = draw_mermaid(graph)
    print(mermaid)
    GRAPH_PATH.parent.mkdir(parents=True, exist_ok=True)
    GRAPH_PATH.write_text(mermaid + "\n", encoding="utf-8")
    print(f"\nSaved: {GRAPH_PATH}", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Agentic ingestion (LangGraph, isolated POC)"
    )
    parser.add_argument("--resume", type=int, help="Resume a document run")
    parser.add_argument(
        "--show-graph", action="store_true", help="Print and save the Mermaid graph"
    )
    parser.add_argument("--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command")
    ingest = sub.add_parser("ingest", help="Ingest a PDF or a folder")
    ingest.add_argument("path")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    agentic = AgenticSettings.from_env(settings)
    agentic.ensure_directories()

    if args.show_graph:
        return cmd_show_graph(agentic)
    if args.resume is not None:
        return cmd_resume(args, agentic)
    if args.command == "ingest":
        return cmd_ingest(args, agentic)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
