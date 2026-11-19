"""LangGraph wiring for the isolated agentic ingestion pipeline."""

from __future__ import annotations

from typing import Any, Callable, Optional

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from ..config import Settings
from ..ingestion.embeddings import get_embeddings
from ..ingestion.indexing import ChromaIndex
from ..llm import get_llm
from .nodes import (
    AgenticContext,
    bm25_node,
    chunk_node,
    cleanup_node,
    dedup_node,
    describe_figure_node,
    extract_pages_node,
    figures_node,
    finalize_node,
    index_node,
    make_node,
    make_send_node,
    merge_figures_node,
    metadata_self_check_node,
    ocr_quality_gate_node,
    ocr_retry_node,
    propose_metadata_node,
    structure_node,
    validate_node,
)
from .settings import AgenticSettings
from .state import AgenticState


def build_context(
    agentic: AgenticSettings,
    *,
    cfg: Optional[Settings] = None,
    llm: Any = None,
    embeddings: Any = None,
    index: Optional[ChromaIndex] = None,
    ocr_func: Optional[Callable] = None,
    ocr_retry_func: Optional[Callable] = None,
) -> AgenticContext:
    cfg = cfg or agentic.base
    llm = llm or get_llm(cfg)
    embeddings = embeddings or get_embeddings(cfg)
    index = index or ChromaIndex(
        cfg,
        embeddings,
        collection_suffix=agentic.collection_suffix,
    )
    return AgenticContext(
        cfg=cfg,
        agentic=agentic,
        llm=llm,
        embeddings=embeddings,
        index=index,
        ocr_func=ocr_func,
        ocr_retry_func=ocr_retry_func,
    )


def _guard(next_node: str):
    def route(state: dict) -> str:
        return "cleanup" if state.get("failed") else next_node

    return route


def build_graph(
    context: AgenticContext,
    *,
    checkpointer: Any = None,
    interrupt_after: Optional[list[str]] = None,
):
    """Compile the agentic ingestion graph.

    The CLI pre-registers the document so thread_id=document_id; entry routing
    skips validate/dedup when document_id is already present. The full
    validate->dedup path remains available for tests and other callers.
    """
    ctx = context
    builder = StateGraph(AgenticState)

    builder.add_node(
        "validate",
        make_node("validate", ctx, lambda state: validate_node(ctx, state)),
    )
    builder.add_node(
        "dedup",
        make_node("dedup", ctx, lambda state: dedup_node(ctx, state)),
    )
    builder.add_node(
        "extract_pages",
        make_node(
            "extract_pages",
            ctx,
            lambda state: extract_pages_node(ctx, state),
        ),
    )
    builder.add_node(
        "ocr_quality_gate",
        make_node(
            "ocr_quality_gate",
            ctx,
            lambda state: ocr_quality_gate_node(ctx, state),
        ),
    )
    builder.add_node(
        "ocr_retry",
        make_node(
            "ocr_retry", ctx, lambda state: ocr_retry_node(ctx, state)
        ),
    )
    builder.add_node(
        "structure",
        make_node(
            "structure", ctx, lambda state: structure_node(ctx, state)
        ),
    )
    builder.add_node(
        "figures",
        make_node("figures", ctx, lambda state: figures_node(ctx, state)),
    )
    builder.add_node(
        "describe_figure",
        make_send_node(
            "describe_figure",
            ctx,
            lambda payload: describe_figure_node(ctx, payload),
        ),
    )
    builder.add_node(
        "merge_figures",
        make_node(
            "merge_figures",
            ctx,
            lambda state: merge_figures_node(ctx, state),
        ),
    )
    builder.add_node(
        "propose_metadata",
        make_node(
            "propose_metadata",
            ctx,
            lambda state: propose_metadata_node(ctx, state),
        ),
    )
    builder.add_node(
        "metadata_self_check",
        make_node(
            "metadata_self_check",
            ctx,
            lambda state: metadata_self_check_node(ctx, state),
        ),
    )
    builder.add_node(
        "chunk",
        make_node("chunk", ctx, lambda state: chunk_node(ctx, state)),
    )
    builder.add_node(
        "index",
        make_node("index", ctx, lambda state: index_node(ctx, state)),
    )
    builder.add_node(
        "bm25",
        make_node("bm25", ctx, lambda state: bm25_node(ctx, state)),
    )
    builder.add_node(
        "finalize",
        make_node(
            "finalize", ctx, lambda state: finalize_node(ctx, state)
        ),
    )
    builder.add_node(
        "cleanup",
        make_node(
            "cleanup", ctx, lambda state: cleanup_node(ctx, state)
        ),
    )

    # Entry: a pre-registered document (CLI) skips validate/dedup so the
    # checkpoint thread id can be the real document_id. A source-path-only
    # invocation runs the full validate -> dedup path.
    builder.add_conditional_edges(
        START,
        lambda state: (
            "extract_pages" if state.get("document_id") else "validate"
        ),
        ["validate", "extract_pages"],
    )

    def after_validate(state: dict) -> str:
        if state.get("failed"):
            return "cleanup"
        return "dedup"

    def after_dedup(state: dict) -> str:
        if state.get("duplicate"):
            return END
        if state.get("failed"):
            return "cleanup"
        return "extract_pages"

    def after_ocr_gate(state: dict) -> str:
        if state.get("failed"):
            return "cleanup"
        if state.get("ocr_retry_pages"):
            return "ocr_retry"
        return "structure"

    def after_ocr_retry(state: dict) -> str:
        return "cleanup" if state.get("failed") else "structure"

    def after_figures(state: dict):
        if state.get("failed"):
            return "cleanup"
        figures = state.get("figures") or []
        if not figures:
            return "merge_figures"
        pdf_path = state["pdf_path"]
        return [
            Send(
                "describe_figure",
                {
                    "figure": figure,
                    "figure_index": index,
                    "pdf_path": pdf_path,
                },
            )
            for index, figure in enumerate(figures, start=1)
        ]

    builder.add_conditional_edges(
        "validate", after_validate, ["dedup", "cleanup"]
    )
    builder.add_conditional_edges(
        "dedup", after_dedup, ["extract_pages", "cleanup", END]
    )
    builder.add_conditional_edges(
        "extract_pages",
        _guard("ocr_quality_gate"),
        ["ocr_quality_gate", "cleanup"],
    )
    builder.add_conditional_edges(
        "ocr_quality_gate",
        after_ocr_gate,
        ["ocr_retry", "structure", "cleanup"],
    )
    builder.add_conditional_edges(
        "ocr_retry", after_ocr_retry, ["structure", "cleanup"]
    )
    builder.add_conditional_edges(
        "structure", _guard("figures"), ["figures", "cleanup"]
    )
    builder.add_conditional_edges(
        "figures",
        after_figures,
        ["describe_figure", "merge_figures", "cleanup"],
    )
    builder.add_edge("describe_figure", "merge_figures")
    builder.add_conditional_edges(
        "merge_figures",
        _guard("propose_metadata"),
        ["propose_metadata", "cleanup"],
    )
    builder.add_conditional_edges(
        "propose_metadata",
        _guard("metadata_self_check"),
        ["metadata_self_check", "cleanup"],
    )
    builder.add_conditional_edges(
        "metadata_self_check",
        _guard("chunk"),
        ["chunk", "cleanup"],
    )
    builder.add_conditional_edges(
        "chunk", _guard("index"), ["index", "cleanup"]
    )
    builder.add_conditional_edges(
        "index", _guard("bm25"), ["bm25", "cleanup"]
    )
    builder.add_conditional_edges(
        "bm25", _guard("finalize"), ["finalize", "cleanup"]
    )
    builder.add_edge("finalize", END)
    builder.add_edge("cleanup", END)

    kwargs = {}
    if interrupt_after:
        kwargs["interrupt_after"] = interrupt_after
    return builder.compile(checkpointer=checkpointer, **kwargs)


def draw_mermaid(graph) -> str:
    return graph.get_graph().draw_mermaid()
