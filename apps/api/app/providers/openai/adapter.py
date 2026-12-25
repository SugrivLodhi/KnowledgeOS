"""OpenAI adapter: Responses API for generation/structured output, Embeddings API for vectors.

This is the only module (together with the Agents SDK runtime builder) that
imports the OpenAI SDK.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import openai
from openai import AsyncOpenAI

from app.core.config import get_settings
from app.providers.base import (
    ChatMessage,
    EmbeddingResult,
    GenerationParams,
    GenerationResult,
    ProviderError,
    StreamEvent,
    StructuredResult,
    T,
    TokenUsage,
)

# Models that reject an explicit temperature (reasoning models). Kept data-driven.
_NO_TEMPERATURE_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")


def _client() -> AsyncOpenAI:
    s = get_settings()
    return AsyncOpenAI(
        api_key=s.openai_api_key,
        base_url=s.openai_base_url,
        timeout=s.openai_timeout_seconds,
        max_retries=s.openai_max_retries,
    )


def _input(messages: list[ChatMessage]) -> Any:  # SDK expects a large TypedDict union
    return [{"role": m.role, "content": m.content} for m in messages]


def _common(params: GenerationParams, instructions: str) -> dict[str, Any]:
    kw: dict[str, Any] = {"model": params.model, "instructions": instructions, "store": False}
    if params.temperature is not None and not params.model.startswith(_NO_TEMPERATURE_PREFIXES):
        kw["temperature"] = params.temperature
    if params.max_output_tokens:
        kw["max_output_tokens"] = params.max_output_tokens
    return kw


def _usage(u: Any) -> TokenUsage:
    if u is None:
        return TokenUsage()
    return TokenUsage(
        input_tokens=getattr(u, "input_tokens", 0) or 0, output_tokens=getattr(u, "output_tokens", 0) or 0
    )


class OpenAIProvider:
    name = "openai"

    def __init__(self, client: AsyncOpenAI | None = None) -> None:
        self._client = client or _client()

    @property
    def client(self) -> AsyncOpenAI:
        return self._client

    async def generate(
        self, *, instructions: str, messages: list[ChatMessage], params: GenerationParams
    ) -> GenerationResult:
        try:
            resp = await self._client.responses.create(input=_input(messages), **_common(params, instructions))
        except openai.OpenAIError as e:
            raise ProviderError(f"OpenAI generation failed: {type(e).__name__}") from e
        return GenerationResult(text=resp.output_text, model=resp.model, usage=_usage(resp.usage))

    async def stream(
        self, *, instructions: str, messages: list[ChatMessage], params: GenerationParams
    ) -> AsyncIterator[StreamEvent]:
        try:
            stream: Any = await self._client.responses.create(
                input=_input(messages), stream=True, **_common(params, instructions)
            )
            async for event in stream:
                etype = getattr(event, "type", "")
                if etype == "response.output_text.delta":
                    yield StreamEvent(delta=event.delta)
                elif etype == "response.completed":
                    yield StreamEvent(done=True, usage=_usage(event.response.usage), model=event.response.model)
                elif etype in ("response.failed", "error"):
                    raise ProviderError("OpenAI stream reported an error")
        except openai.OpenAIError as e:
            raise ProviderError(f"OpenAI streaming failed: {type(e).__name__}") from e

    async def generate_structured(
        self, *, instructions: str, messages: list[ChatMessage], schema: type[T], params: GenerationParams
    ) -> StructuredResult[T]:
        try:
            resp = await self._client.responses.parse(
                input=_input(messages), text_format=schema, **_common(params, instructions)
            )
        except openai.OpenAIError as e:
            raise ProviderError(f"OpenAI structured generation failed: {type(e).__name__}") from e
        parsed = resp.output_parsed
        if parsed is None:
            raise ProviderError("Model returned no parsable structured output (refusal or empty)")
        return StructuredResult(value=parsed, model=resp.model, usage=_usage(resp.usage))

    async def embed(self, texts: list[str], *, model: str, dimensions: int) -> EmbeddingResult:
        try:
            resp = await self._client.embeddings.create(input=texts, model=model, dimensions=dimensions)
        except openai.OpenAIError as e:
            raise ProviderError(f"OpenAI embedding failed: {type(e).__name__}") from e
        vectors = [d.embedding for d in sorted(resp.data, key=lambda d: d.index)]
        return EmbeddingResult(
            vectors=vectors, model=resp.model, usage=TokenUsage(input_tokens=resp.usage.prompt_tokens)
        )
