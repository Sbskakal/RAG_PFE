"""Configuration for the isolated agentic ingestion path."""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

from ..config import Settings, settings


def _flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class AgenticSettings:
    base: Settings
    enabled: bool
    llm_routing: bool
    max_retries: int
    collection_suffix: str
    checkpointer: str
    sqlite_path: Path
    bm25_path: Path
    ocr_retry_dpi: int
    ocr_retry_langs: str

    @classmethod
    def from_env(cls, base: Settings = settings) -> "AgenticSettings":
        data_dir = base.data_dir
        checkpointer = os.getenv("AGENTIC_CHECKPOINTER", "sqlite").strip().lower()
        if checkpointer not in {"memory", "sqlite", "postgres"}:
            checkpointer = "sqlite"

        return cls(
            base=base,
            enabled=_flag("AGENTIC_INGESTION_ENABLED", False),
            llm_routing=_flag("AGENTIC_LLM_ROUTING", False),
            max_retries=max(
                0, _int("AGENTIC_MAX_RETRIES", 1)
            ),
            collection_suffix=os.getenv("AGENTIC_COLLECTION_SUFFIX", "_agentic"),
            checkpointer=checkpointer,
            sqlite_path=Path(
                os.getenv(
                    "AGENTIC_SQLITE_PATH",
                    str(data_dir / "agentic_checkpoints.sqlite"),
                )
            ).resolve(),
            bm25_path=Path(
                os.getenv(
                    "AGENTIC_BM25_PATH",
                    str(data_dir / "bm25_agentic.pkl"),
                )
            ).resolve(),
            ocr_retry_dpi=_int("AGENTIC_OCR_RETRY_DPI", 300),
            ocr_retry_langs=os.getenv("AGENTIC_OCR_RETRY_LANGS", "").strip(),
        )

    def ensure_directories(self) -> None:
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self.bm25_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def bm25_cfg(self) -> Settings:
        """A Settings copy that points BM25 at the agentic-only file."""
        return replace(self.base, bm25_path=self.bm25_path)
