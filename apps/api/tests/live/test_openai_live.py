"""Live OpenAI checks. Excluded by default (`-m 'not openai'` in pytest addopts).

Run with a real key:  OPENAI_API_KEY=sk-... uv run pytest -m openai tests/live
Uses the configured MODEL_FAST / MODEL_EMBEDDING; keeps prompts tiny to bound cost.
"""

from __future__ import annotations

import os

import pytest
from pydantic import BaseModel

from app.core.config import get_settings
from app.providers.base import ChatMessage, GenerationParams

pytestmark = [
    pytest.mark.openai,
    pytest.mark.skipif(not os.environ.get("LIVE_OPENAI_API_KEY"), reason="set LIVE_OPENAI_API_KEY to run"),
]


@pytest.fixture
def provider():
    from openai import AsyncOpenAI

    from app.providers.openai.adapter import OpenAIProvider

    return OpenAIProvider(AsyncOpenAI(api_key=os.environ["LIVE_OPENAI_API_KEY"], max_retries=2))


async def test_live_generate(provider):
    out = await provider.generate(
        instructions="Reply with exactly the word: pong",
        messages=[ChatMessage(role="user", content="ping")],
        params=GenerationParams(model=get_settings().model_fast, max_output_tokens=64),
    )
    assert "pong" in out.text.lower() and out.usage.input_tokens > 0


class Capital(BaseModel):
    country: str
    capital: str


async def test_live_structured(provider):
    out = await provider.generate_structured(
        instructions="Extract the country and its capital.",
        messages=[ChatMessage(role="user", content="The capital of France is Paris.")],
        schema=Capital,
        params=GenerationParams(model=get_settings().model_fast, max_output_tokens=200),
    )
    assert out.value.capital.lower() == "paris"


async def test_live_stream(provider):
    chunks = [
        e
        async for e in provider.stream(
            instructions="Count from 1 to 3 separated by spaces.",
            messages=[ChatMessage(role="user", content="go")],
            params=GenerationParams(model=get_settings().model_fast, max_output_tokens=64),
        )
    ]
    assert any(e.delta for e in chunks) and chunks[-1].done


async def test_live_embeddings(provider):
    s = get_settings()
    out = await provider.embed(["hello world", "bonjour"], model=s.model_embedding, dimensions=s.embedding_dimensions)
    assert len(out.vectors) == 2 and len(out.vectors[0]) == s.embedding_dimensions
