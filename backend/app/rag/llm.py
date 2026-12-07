"""LLM providers used by the RAG chat and the ingestion graph."""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional, Protocol

from ..config import Settings, settings

logger = logging.getLogger(__name__)


class LLMProvider(Protocol):
    """Minimal chat contract shared by the providers."""

    name: str

    def chat(self, messages: list[dict[str, str]]) -> str:
        ...


class FakeLLM:
    """Deterministic provider used by tests and as an offline fallback."""

    name = "fake"

    def chat(self, messages: list[dict[str, str]]) -> str:
        return "Fake LLM answer based on the retrieved context. Sources: [1]."


class DeepSeekLLM:
    """OpenAI-compatible DeepSeek client."""

    name = "deepseek"

    def __init__(self, cfg: Settings) -> None:
        from openai import OpenAI

        self._client = OpenAI(
            api_key=cfg.llm_api_key,
            base_url=cfg.llm_base_url,
        )
        self._model = cfg.llm_model

    def _request(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: Optional[int] = None,
    ) -> str:
        attempts = 3
        for attempt in range(attempts):
            try:
                kwargs = {
                    "model": self._model,
                    "messages": messages,
                    "temperature": temperature,
                }
                if max_tokens is not None:
                    kwargs["max_tokens"] = max_tokens
                response = self._client.chat.completions.create(**kwargs)
                return (response.choices[0].message.content or "").strip()
            except Exception as exc:  # pragma: no cover - network dependent
                status = getattr(exc, "status_code", None)
                transient = (
                    status in {429, 500, 502, 503, 504}
                    or type(exc).__name__
                    in {
                        "APITimeoutError",
                        "APIConnectionError",
                        "RateLimitError",
                        "InternalServerError",
                    }
                )
                if transient and attempt < attempts - 1:
                    delay = 2**attempt
                    logger.warning(
                        "Transient LLM error (%s), retrying in %ss", exc, delay
                    )
                    time.sleep(delay)
                    continue
                logger.warning("LLM call failed: %s", exc)
                return ""
        return ""

    def chat(self, messages: list[dict[str, str]]) -> str:
        return self._request(messages, temperature=0.2, max_tokens=1024)


def get_llm(cfg: Settings = settings) -> LLMProvider:
    provider = cfg.llm_provider.lower()
    if provider == "deepseek" and cfg.llm_api_key:
        try:
            return DeepSeekLLM(cfg)
        except Exception as exc:  # pragma: no cover - optional dependency
            logger.warning("DeepSeek provider unavailable: %s", exc)
    if provider != "fake":
        logger.warning("Using FakeLLM (provider=%s)", provider)
    return FakeLLM()


def get_langchain_chat_model(cfg: Settings = settings):
    """Return the configured LLM as a LangChain chat model.

    Used by the ingestion graph for structured metadata extraction. DeepSeek
    exposes an OpenAI-compatible endpoint, so ``ChatOpenAI`` is enough.
    """
    if not cfg.llm_api_key:
        raise RuntimeError(
            "No LLM API key configured; set DEEPSEEK_API_KEY or LLM_API_KEY."
        )
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=cfg.llm_model,
        api_key=cfg.llm_api_key,
        base_url=cfg.llm_base_url,
        temperature=0.0,
        max_retries=2,
    )


_chat_llm: Optional[LLMProvider] = None
_chat_llm_lock = threading.Lock()


def get_chat_llm(cfg: Settings = settings) -> LLMProvider:
    """Process-wide cached provider used by ``POST /chat``."""
    global _chat_llm
    if _chat_llm is None:
        with _chat_llm_lock:
            if _chat_llm is None:
                _chat_llm = get_llm(cfg)
    return _chat_llm
