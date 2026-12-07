"""Application settings loaded from environment variables / backend/.env."""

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


def _origins(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(part.strip() for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class Settings:
    database_url: str
    jwt_secret_key: str
    access_token_expire_minutes: int
    cors_origins: tuple[str, ...]

    pdf_dir: Path
    data_dir: Path
    chroma_dir: Path
    max_upload_mb: int

    embedding_provider: str
    embedding_model: str
    embedding_device: str
    embedding_batch_size: int

    llm_provider: str
    llm_model: str
    llm_api_key: str
    llm_base_url: str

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
            jwt_secret_key=_env("JWT_SECRET_KEY", "dev-only-change-me"),
            access_token_expire_minutes=_env_int(
                "ACCESS_TOKEN_EXPIRE_MINUTES", 60 * 24
            ),
            cors_origins=_origins(
                "CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173",
            ),
            pdf_dir=Path(_env("PDF_DIR", str(PROJECT_DIR / "pdf"))).resolve(),
            data_dir=data_dir,
            chroma_dir=Path(_env("CHROMA_DIR", str(data_dir / "chroma"))).resolve(),
            max_upload_mb=_env_int("MAX_UPLOAD_MB", 50),
            embedding_provider=_env("EMBEDDING_PROVIDER", "sentence").lower(),
            embedding_model=_env(
                "EMBEDDING_MODEL",
                "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            ),
            embedding_device=_env("EMBEDDING_DEVICE", "cpu"),
            embedding_batch_size=_env_int("EMBEDDING_BATCH_SIZE", 32),
            llm_provider=provider,
            llm_model=_env("LLM_MODEL", "deepseek-chat"),
            llm_api_key=api_key,
            llm_base_url=_env("LLM_BASE_URL", "https://api.deepseek.com"),
        )

    def ensure_directories(self) -> None:
        self.pdf_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.chroma_dir.mkdir(parents=True, exist_ok=True)


settings = Settings.from_env()
