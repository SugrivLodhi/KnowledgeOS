"""Estimated model pricing (USD per 1M tokens).

Prices change; this table is an *estimate* and is overridable without code changes
via the MODEL_PRICING_JSON env var, e.g.
  MODEL_PRICING_JSON='{"gpt-5.6-luna": [1.25, 10.0], "text-embedding-3-small": {"input": 0.02, "output": 0}}'
Models absent from the table are recorded with cost 0 and flagged ``priced=False``.
"""

from __future__ import annotations

import json
import os
from decimal import Decimal
from functools import lru_cache

_DEFAULT: dict[str, tuple[float, float]] = {
    "text-embedding-3-small": (0.02, 0.0),
    "text-embedding-3-large": (0.13, 0.0),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "fake-chat": (0.0, 0.0),
    "fake-embedding": (0.0, 0.0),
}


@lru_cache
def pricing_table() -> dict[str, tuple[float, float]]:
    table = dict(_DEFAULT)
    raw = os.environ.get("MODEL_PRICING_JSON")
    if raw:
        for k, v in json.loads(raw).items():
            # Accept [input, output] or {"input": .., "output": ..} (USD per 1M tokens).
            if isinstance(v, dict):
                table[k] = (float(v.get("input", 0)), float(v.get("output", 0)))
            else:
                table[k] = (float(v[0]), float(v[1]))
    return table


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> tuple[Decimal, bool]:
    price = pricing_table().get(model)
    if price is None:
        return Decimal(0), False
    cost = (Decimal(str(price[0])) * input_tokens + Decimal(str(price[1])) * output_tokens) / Decimal(1_000_000)
    return cost.quantize(Decimal("0.000001")), True
