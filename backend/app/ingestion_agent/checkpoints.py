"""Checkpointer factory for the agentic ingestion graph.

Memory and SQLite are used by tests and local runs. PostgreSQL is optional and
comes from requirements-agentic.txt; its .setup() is invoked only when the
postgres checkpointer is selected, never by the memory/sqlite tests.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from .settings import AgenticSettings


@contextmanager
def checkpointer_context(agentic: AgenticSettings) -> Iterator[object]:
    kind = agentic.checkpointer
    if kind == "memory":
        yield MemorySaver()
        return

    if kind == "sqlite":
        agentic.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with SqliteSaver.from_conn_string(str(agentic.sqlite_path)) as saver:
            yield saver
        return

    if kind == "postgres":
        try:
            from langgraph.checkpoint.postgres import PostgresSaver
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError(
                "AGENTIC_CHECKPOINTER=postgres requires "
                "backend/requirements-agentic.txt to be installed."
            ) from exc
        with PostgresSaver.from_conn_string(
            agentic.base.database_url
        ) as saver:  # pragma: no cover - Docker integration only
            saver.setup()
            yield saver
        return

    raise ValueError(f"Unsupported checkpointer: {kind!r}")
