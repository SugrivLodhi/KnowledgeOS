"""Provider selection. The rest of the app calls ``get_llm()`` / ``get_embedder()``."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.providers.base import EmbeddingProvider, LLMProvider


@lru_cache
def _provider() -> LLMProvider:
    if get_settings().resolved_ai_provider == "openai":
        from app.providers.openai.adapter import OpenAIProvider

        return OpenAIProvider()  # type: ignore[return-value]
    from app.providers.fake.provider import FakeProvider

    return FakeProvider()  # type: ignore[return-value]


def get_llm() -> LLMProvider:
    return _provider()


def get_embedder() -> EmbeddingProvider:
    return _provider()  # type: ignore[return-value]


def provider_name() -> str:
    return get_settings().resolved_ai_provider


def reset_providers() -> None:
    _provider.cache_clear()
