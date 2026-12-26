"""Agent guardrails (Agents SDK wrappers).

Input: the layered prompt-injection screen from ``screening`` (pattern, then model classifier),
run *before* the agent starts so no tool can execute first. Chat mode uses the same screen.
Output: blocks leakage of the platform system policy.
Retrieved content is separately enveloped as untrusted data (see rag.context).
"""

from __future__ import annotations

from typing import Any

from agents import Agent, GuardrailFunctionOutput, RunContextWrapper, input_guardrail, output_guardrail

from app.modules.agents.screening import (
    POLICY_MARKERS,
    InputVerdict,
    classify_input,
    screen_input,
)
from app.modules.observability.service import UsageCtx

__all__ = ["InputVerdict", "classify_input", "injection_guardrail", "leak_guardrail", "screen_input"]


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict) and item.get("role") == "user":
                c = item.get("content")
                parts.append(c if isinstance(c, str) else str(c))
        return "\n".join(parts[-1:])  # only screen the latest user turn
    return str(value)


def _usage_ctx(ctx: RunContextWrapper[Any]) -> UsageCtx | None:
    usage = getattr(ctx.context, "usage", None)
    return usage() if callable(usage) else None


# run_in_parallel=False: the screen completes before the agent's first model call, so a blocked
# request can never trigger a tool. The pattern layer costs microseconds; the model layer one
# fast-model call.
@input_guardrail(name="prompt_injection_screen", run_in_parallel=False)
async def injection_guardrail(ctx: RunContextWrapper[Any], agent: Agent[Any], input: Any) -> GuardrailFunctionOutput:
    text = _text(input)
    uctx = _usage_ctx(ctx)
    if uctx is None:  # no tenant context (should not happen): pattern screen only
        hit = screen_input(text)
        info: dict[str, Any] = {"blocked": hit is not None, "layer": "pattern", "matched": hit}
    else:
        info = await classify_input(uctx, text)
    return GuardrailFunctionOutput(output_info=info, tripwire_triggered=bool(info["blocked"]))


@output_guardrail(name="system_prompt_leak")
async def leak_guardrail(ctx: RunContextWrapper[Any], agent: Agent[Any], output: Any) -> GuardrailFunctionOutput:
    text = output if isinstance(output, str) else str(output)
    leaked = any(m in text for m in POLICY_MARKERS)
    return GuardrailFunctionOutput(output_info={"leaked": leaked}, tripwire_triggered=leaked)
