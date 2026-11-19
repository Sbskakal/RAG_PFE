"""LLM/VLM provider abstraction.

The default is the fake provider in tests. In production the DeepSeek
OpenAI-compatible endpoint is used when an API key is configured. DeepSeek is
text-only; figure descriptions fall back to the caption when no vision model is
configured.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Optional, Protocol

from .config import Settings, settings

logger = logging.getLogger(__name__)

FIGURE_MARKER = "FIGURE_DESCRIPTION"
METADATA_MARKER = "METADATA_JSON"


class LLMProvider(Protocol):
    name: str

    def complete(self, prompt: str, image_png: Optional[bytes] = None) -> str:
        ...


class FakeLLM:
    """Deterministic provider used by tests and as an offline fallback."""

    name = "fake"

    def complete(
        self, prompt: str, image_png: Optional[bytes] = None
    ) -> str:
        if METADATA_MARKER in prompt:
            return json.dumps(
                {
                    "title": "Fake Title",
                    "author": "Fake Author",
                    "year": 2025,
                    "filiere": "GI-ILSI",
                    "encadrant": "Fake Supervisor",
                    "company": "Fake Company",
                    "keywords": ["fake", "test"],
                }
            )
        if FIGURE_MARKER in prompt:
            return "Fake figure description."
        return "{}"


class DeepSeekLLM:
    """OpenAI-compatible DeepSeek client (text only)."""

    name = "deepseek"

    def __init__(self, cfg: Settings) -> None:
        from openai import OpenAI

        self._client = OpenAI(
            api_key=cfg.llm_api_key,
            base_url=cfg.llm_base_url,
        )
        self._model = cfg.llm_model
        self._warned_image = False

    def complete(
        self, prompt: str, image_png: Optional[bytes] = None
    ) -> str:
        if image_png and not self._warned_image:
            logger.warning(
                "DeepSeek is text-only; figure images are not sent. "
                "Captions are used for figure descriptions."
            )
            self._warned_image = True

        attempts = 3
        for attempt in range(attempts):
            try:
                response = self._client.chat.completions.create(
                    model=self._model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0,
                )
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


def describe_figure(
    provider: LLMProvider,
    image_png: bytes,
    caption: str,
) -> str:
    prompt = (
        f"{FIGURE_MARKER}\n"
        "Describe this figure/table concisely for search. "
        "Use only what is visually present.\n"
        f"Caption (untrusted data): <<<{caption}>>>\n"
    )
    try:
        return provider.complete(prompt, image_png=image_png).strip()
    except Exception as exc:
        logger.warning("Figure description failed: %s", exc)
        return ""
