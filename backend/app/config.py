"""Shared settings for the ingestion pipeline."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent

load_dotenv(BACKEND_DIR / ".env")


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    database_url: str
    pdf_dir: Path
    data_dir: Path
    chroma_dir: Path
    bm25_path: Path
    max_upload_mb: int
    chunk_tokens: int
    chunk_overlap_ratio: float
    embedding_provider: str
    embedding_model: str
    embedding_device: str
    embedding_batch_size: int
    ocr_langs: str
    ocr_min_chars: int
    figure_min_pixels: int
    figure_dpi: int
    metadata_pages: int
    llm_provider: str
    llm_model: str
    llm_api_key: str
    llm_base_url: str
    metadata_max_chars: int

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(_env("DATA_DIR", str(BACKEND_DIR / "data"))).resolve()
        api_key = (
            os.getenv("DEEPSEEK_API_KEY")
            or os.environ.get("DEEPSEEK-API-KEY", "")
            or os.getenv("LLM_API_KEY", "")
        )
        provider = _env("LLM_PROVIDER", "auto").lower()
        if provider == "auto":
            provider = "deepseek" if api_key else "fake"

        return cls(
            database_url=_env(
                "DATABASE_URL",
                "postgresql://postgres:123@127.0.0.1:5432/rag_db",
            ),
            pdf_dir=Path(_env("PDF_DIR", str(PROJECT_DIR / "pdf"))).resolve(),
            data_dir=data_dir,
            chroma_dir=Path(_env("CHROMA_DIR", str(data_dir / "chroma"))).resolve(),
            bm25_path=Path(_env("BM25_PATH", str(data_dir / "bm25.pkl"))).resolve(),
            max_upload_mb=_env_int("MAX_UPLOAD_MB", 50),
            chunk_tokens=_env_int("CHUNK_TOKENS", 500),
            chunk_overlap_ratio=_env_float("CHUNK_OVERLAP_RATIO", 0.12),
            embedding_provider=_env("EMBEDDING_PROVIDER", "sentence").lower(),
            embedding_model=_env(
                "EMBEDDING_MODEL",
                "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            ),
            embedding_device=_env("EMBEDDING_DEVICE", "cpu"),
            embedding_batch_size=_env_int("EMBEDDING_BATCH_SIZE", 32),
            ocr_langs=_env("OCR_LANGS", "fra+eng"),
            ocr_min_chars=_env_int("OCR_MIN_CHARS", 40),
            figure_min_pixels=_env_int("FIGURE_MIN_PIXELS", 80),
            figure_dpi=_env_int("FIGURE_DPI", 150),
            metadata_pages=_env_int("METADATA_PAGES", 2),
            llm_provider=provider,
            llm_model=_env("LLM_MODEL", "deepseek-chat"),
            llm_api_key=api_key,
            llm_base_url=_env("LLM_BASE_URL", "https://api.deepseek.com"),
            metadata_max_chars=_env_int("METADATA_MAX_CHARS", 12000),
        )

    def ensure_directories(self) -> None:
        self.pdf_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.chroma_dir.mkdir(parents=True, exist_ok=True)


settings = Settings.from_env()
