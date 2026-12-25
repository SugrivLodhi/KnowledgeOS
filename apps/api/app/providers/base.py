"""Provider-neutral AI interfaces.

Application code depends only on these protocols. OpenAI specifics live in
``app.providers.openai``; a deterministic offline implementation lives in
``app.providers.fake`` (tests, CI, keyless development).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel

Role = Literal["system", "user", "assistant", "developer"]
T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str


@dataclass
class GenerationParams:
    model: str
    temperature: float | None = None
    max_output_tokens: int | None = None


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class GenerationResult:
    text: str
    model: str
    usage: TokenUsage = field(default_factory=TokenUsage)


@dataclass
class StructuredResult[T2]:
    value: T2
    model: str
    usage: TokenUsage = field(default_factory=TokenUsage)


@dataclass
class StreamEvent:
    """Either a text delta or the terminal event carrying usage."""

    delta: str = ""
    done: bool = False
    usage: TokenUsage | None = None
    model: str | None = None


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    model: str
    usage: TokenUsage = field(default_factory=TokenUsage)


class LLMProvider(Protocol):
    name: str

    async def generate(
        self, *, instructions: str, messages: list[ChatMessage], params: GenerationParams
    ) -> GenerationResult: ...

    def stream(
        self, *, instructions: str, messages: list[ChatMessage], params: GenerationParams
    ) -> AsyncIterator[StreamEvent]: ...

    async def generate_structured(
        self, *, instructions: str, messages: list[ChatMessage], schema: type[T], params: GenerationParams
    ) -> StructuredResult[T]: ...


class EmbeddingProvider(Protocol):
    name: str

    async def embed(self, texts: list[str], *, model: str, dimensions: int) -> EmbeddingResult: ...


class ProviderError(Exception):
    """Raised by adapters for provider failures after retries are exhausted."""


# Fake-provider heuristics for structured outputs are registered next to the schema
# that needs them, keeping the fake provider generic.
FakeStructuredHandler = Callable[[str, list[ChatMessage]], Any]
FAKE_STRUCTURED_HANDLERS: dict[type[BaseModel], FakeStructuredHandler] = {}


def register_fake_structured(schema: type[BaseModel]) -> Callable[[FakeStructuredHandler], FakeStructuredHandler]:
    def deco(fn: FakeStructuredHandler) -> FakeStructuredHandler:
        FAKE_STRUCTURED_HANDLERS[schema] = fn
        return fn

    return deco
