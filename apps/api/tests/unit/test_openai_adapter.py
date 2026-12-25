"""OpenAI adapter tests: the real SDK client over an in-process httpx transport.

No network and no API key: requests are captured and canned Responses/Embeddings
API payloads are returned, so request shaping (model, instructions, store=False,
temperature rules), response mapping, streaming and error translation are all
exercised through the actual SDK.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from openai import AsyncOpenAI
from pydantic import BaseModel

from app.providers.base import ChatMessage, GenerationParams, ProviderError
from app.providers.openai.adapter import OpenAIProvider


def _message_response(text: str, model: str = "gpt-test") -> dict[str, Any]:
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": model,
        "status": "completed",
        "output": [
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "usage": {
            "input_tokens": 11,
            "output_tokens": 7,
            "total_tokens": 18,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }


class Recorder:
    def __init__(self, handler: Any) -> None:
        self.requests: list[httpx.Request] = []
        self.handler = handler

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)

    def body(self, i: int = -1) -> dict[str, Any]:
        return json.loads(self.requests[i].content)


def _provider(handler: Any) -> tuple[OpenAIProvider, Recorder]:
    rec = Recorder(handler)
    client = AsyncOpenAI(
        api_key="test-key",
        base_url="https://api.test/v1",
        max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(rec)),
    )
    return OpenAIProvider(client), rec


MSGS = [ChatMessage(role="user", content="Hello?")]


async def test_generate_shapes_request_and_maps_usage():
    p, rec = _provider(lambda r: httpx.Response(200, json=_message_response("Hi there")))
    out = await p.generate(
        instructions="Be brief.",
        messages=MSGS,
        params=GenerationParams(model="custom-chat-model", temperature=0.3, max_output_tokens=200),
    )
    assert out.text == "Hi there" and out.model == "gpt-test"
    assert (out.usage.input_tokens, out.usage.output_tokens) == (11, 7)
    req = rec.requests[0]
    assert req.url.path == "/v1/responses"
    assert req.headers["authorization"] == "Bearer test-key"
    body = rec.body()
    assert body["model"] == "custom-chat-model"
    assert body["instructions"] == "Be brief."
    assert body["store"] is False
    assert body["temperature"] == 0.3 and body["max_output_tokens"] == 200
    assert body["input"] == [{"role": "user", "content": "Hello?"}]


@pytest.mark.parametrize("model", ["gpt-5.6-luna", "o3-mini", "gpt-6"])
async def test_reasoning_models_omit_temperature(model):
    p, rec = _provider(lambda r: httpx.Response(200, json=_message_response("ok")))
    await p.generate(instructions="", messages=MSGS, params=GenerationParams(model=model, temperature=0.9))
    assert "temperature" not in rec.body()


async def test_errors_are_translated_without_leaking_details():
    p, _ = _provider(lambda r: httpx.Response(401, json={"error": {"message": "Incorrect API key sk-secret"}}))
    with pytest.raises(ProviderError) as exc:
        await p.generate(instructions="", messages=MSGS, params=GenerationParams(model="m"))
    assert "AuthenticationError" in str(exc.value)
    assert "sk-secret" not in str(exc.value)


async def test_rate_limit_and_server_errors_raise_provider_error():
    for status in (429, 500):
        p, _ = _provider(lambda r, s=status: httpx.Response(s, json={"error": {"message": "x"}}))
        with pytest.raises(ProviderError):
            await p.generate(instructions="", messages=MSGS, params=GenerationParams(model="m"))


class Verdict(BaseModel):
    score: float
    reason: str


async def test_structured_output_parses_into_schema():
    payload = _message_response(json.dumps({"score": 0.75, "reason": "grounded"}))
    p, rec = _provider(lambda r: httpx.Response(200, json=payload))
    out = await p.generate_structured(
        instructions="Judge.", messages=MSGS, schema=Verdict, params=GenerationParams(model="m")
    )
    assert out.value == Verdict(score=0.75, reason="grounded")
    fmt = rec.body()["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert set(fmt["schema"]["properties"]) == {"score", "reason"}


async def test_structured_refusal_raises():
    payload = _message_response("")
    payload["output"][0]["content"] = [{"type": "refusal", "refusal": "I can't help with that."}]
    p, _ = _provider(lambda r: httpx.Response(200, json=payload))
    with pytest.raises(ProviderError, match="no parsable structured output"):
        await p.generate_structured(instructions="", messages=MSGS, schema=Verdict, params=GenerationParams(model="m"))


def _sse(events: list[dict[str, Any]]) -> bytes:
    return b"".join(
        f"event: {e['type']}\ndata: {json.dumps({**e, 'sequence_number': i})}\n\n".encode()
        for i, e in enumerate(events)
    )


async def test_stream_yields_deltas_then_done_with_usage():
    final = _message_response("Hello world", model="gpt-stream")
    events = [
        {"type": "response.created", "response": {**final, "status": "in_progress", "output": []}},
        {
            "type": "response.output_text.delta",
            "item_id": "msg_1",
            "output_index": 0,
            "content_index": 0,
            "delta": "Hello ",
            "logprobs": [],
        },
        {
            "type": "response.output_text.delta",
            "item_id": "msg_1",
            "output_index": 0,
            "content_index": 0,
            "delta": "world",
            "logprobs": [],
        },
        {"type": "response.completed", "response": final},
    ]
    p, rec = _provider(
        lambda r: httpx.Response(200, content=_sse(events), headers={"content-type": "text/event-stream"})
    )
    got = [e async for e in p.stream(instructions="", messages=MSGS, params=GenerationParams(model="m"))]
    assert [e.delta for e in got if e.delta] == ["Hello ", "world"]
    done = got[-1]
    assert done.done and done.model == "gpt-stream" and done.usage is not None and done.usage.output_tokens == 7
    assert rec.body()["stream"] is True


async def test_stream_failure_event_raises():
    events = [{"type": "error", "code": "server_error", "message": "boom", "param": None}]
    p, _ = _provider(lambda r: httpx.Response(200, content=_sse(events), headers={"content-type": "text/event-stream"}))
    with pytest.raises(ProviderError):
        async for _ in p.stream(instructions="", messages=MSGS, params=GenerationParams(model="m")):
            pass


async def test_embed_orders_vectors_by_index_and_passes_dimensions():
    payload = {
        "object": "list",
        "model": "text-embedding-3-small",
        "data": [
            {"object": "embedding", "index": 1, "embedding": [0.0, 1.0]},
            {"object": "embedding", "index": 0, "embedding": [1.0, 0.0]},
        ],
        "usage": {"prompt_tokens": 5, "total_tokens": 5},
    }
    p, rec = _provider(lambda r: httpx.Response(200, json=payload))
    out = await p.embed(["a", "b"], model="text-embedding-3-small", dimensions=2)
    assert out.vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert out.usage.input_tokens == 5
    body = rec.body()
    assert rec.requests[0].url.path == "/v1/embeddings"
    assert body["dimensions"] == 2 and body["input"] == ["a", "b"]
