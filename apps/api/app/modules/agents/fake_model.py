"""Deterministic offline model for the Agents SDK (tests, CI, keyless development).

Policy (per model call):
* If the latest input item is a tool result → answer from it (cites any [n] markers it contains).
* Else, if the user message contains ``tool:<name> {json}`` → call that tool with those arguments.
* Else, if ``knowledge_search`` is available → call it with the user's message.
* Else → answer directly.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

from agents import Model, ModelResponse, ModelSettings, ModelTracing, Usage
from agents.testing import assistant_message, function_call

from app.core.tokens import count_tokens

_DIRECTIVE = re.compile(r"tool:([a-zA-Z0-9_\-]+)\s*(\{.*\})?", re.S)


def _text_of(item: Any) -> str:
    content = item.get("content") if isinstance(item, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return ""


def _tool_names(tools: list[Any]) -> list[str]:
    return [getattr(t, "name", "") for t in tools]


class FakeAgentModel(Model):
    def __init__(self, name: str = "fake-chat") -> None:
        self.name = name
        self._counter = 0

    def _usage(self, input: str | list[Any], out: str) -> Usage:
        text = input if isinstance(input, str) else json.dumps(input, default=str)
        i, o = count_tokens(text), count_tokens(out)
        return Usage(requests=1, input_tokens=i, output_tokens=o, total_tokens=i + o)

    async def get_response(
        self,
        system_instructions: str | None,
        input: str | list[Any],
        model_settings: ModelSettings,
        tools: list[Any],
        output_schema: Any,
        handoffs: list[Any],
        tracing: ModelTracing,
        *,
        previous_response_id: str | None = None,
        conversation_id: str | None = None,
        prompt: Any = None,
    ) -> ModelResponse:
        self._counter += 1
        items = [{"role": "user", "content": input}] if isinstance(input, str) else list(input)
        last = items[-1] if items else {}
        names = _tool_names(tools)
        last_type = last.get("type") if isinstance(last, dict) else getattr(last, "type", None)

        if last_type == "function_call_output":
            raw = last.get("output") if isinstance(last, dict) else getattr(last, "output", "")
            output = raw if isinstance(raw, str) else json.dumps(raw, default=str)
            cites = re.findall(r"\[(\d+)\]", output)[:2]
            snippet = " ".join(output.split())[:400]
            text = f"Here is what I found: {snippet}" + (
                "".join(f" [{c}]" for c in dict.fromkeys(cites)) if cites else ""
            )
            return ModelResponse(
                output=[assistant_message(text, item_id=f"msg-{self._counter}")],
                usage=self._usage(input, text),
                response_id=f"fake-{self._counter}",
            )

        user_text = ""
        for it in reversed(items):
            if isinstance(it, dict) and it.get("role") == "user":
                user_text = _text_of(it)
                break
        m = _DIRECTIVE.search(user_text)
        if m and m.group(1) in names:
            args = m.group(2) or "{}"
            call = function_call(m.group(1), args, call_id=f"call-{self._counter}")
            return ModelResponse(output=[call], usage=self._usage(input, args), response_id=f"fake-{self._counter}")
        if "knowledge_search" in names and user_text:
            args = json.dumps({"query": user_text[:500]})
            call = function_call("knowledge_search", args, call_id=f"call-{self._counter}")
            return ModelResponse(output=[call], usage=self._usage(input, args), response_id=f"fake-{self._counter}")
        text = f"I don't have a tool for that, but here is my answer to: {user_text[:200]}"
        return ModelResponse(
            output=[assistant_message(text, item_id=f"msg-{self._counter}")],
            usage=self._usage(input, text),
            response_id=f"fake-{self._counter}",
        )

    def stream_response(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:  # pragma: no cover
        raise NotImplementedError("Agent runs execute non-streaming; events are published via run hooks")
