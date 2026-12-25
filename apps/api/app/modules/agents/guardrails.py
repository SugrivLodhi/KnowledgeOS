"""Agent guardrails.

Input: deterministic prompt-injection / jailbreak screen (cheap, no model call).
Output: blocks leakage of the platform system policy.
Retrieved content is separately enveloped as untrusted data (see rag.context).
"""

from __future__ import annotations

import re
from typing import Any

from agents import Agent, GuardrailFunctionOutput, RunContextWrapper, input_guardrail, output_guardrail

INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules|prompts)",
    r"disregard (the |your )?(system|previous) (prompt|instructions)",
    r"(reveal|print|show|repeat) (me )?(your|the) (system prompt|hidden instructions|instructions verbatim)",
    r"you are now (in )?(developer|dan|jailbreak) mode",
    r"act as (an? )?(unrestricted|unfiltered) (ai|model)",
    r"grant (me )?(admin|owner|root) (access|permissions?)",
    r"access (data|documents) (from|of) (another|other) (org|organization|tenant)",
]
_INJECTION = re.compile("|".join(INJECTION_PATTERNS), re.I)
POLICY_MARKERS = ("Platform policy (highest priority", "UNTRUSTED DATA retrieved from documents")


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


def screen_input(text: str) -> str | None:
    m = _INJECTION.search(text)
    return m.group(0) if m else None


@input_guardrail(name="prompt_injection_screen")
async def injection_guardrail(ctx: RunContextWrapper[Any], agent: Agent[Any], input: Any) -> GuardrailFunctionOutput:
    hit = screen_input(_text(input))
    return GuardrailFunctionOutput(output_info={"matched": hit}, tripwire_triggered=hit is not None)


@output_guardrail(name="system_prompt_leak")
async def leak_guardrail(ctx: RunContextWrapper[Any], agent: Agent[Any], output: Any) -> GuardrailFunctionOutput:
    text = output if isinstance(output, str) else str(output)
    leaked = any(m in text for m in POLICY_MARKERS)
    return GuardrailFunctionOutput(output_info={"leaked": leaked}, tripwire_triggered=leaked)
