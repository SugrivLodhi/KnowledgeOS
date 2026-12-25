"""Token counting. Uses tiktoken (o200k_base); falls back to a ~4 chars/token
estimate if the encoding cannot be loaded (e.g. fully offline environment)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import structlog

log = structlog.get_logger(__name__)


@lru_cache
def _encoding() -> Any | None:
    try:
        import tiktoken

        return tiktoken.get_encoding("o200k_base")
    except Exception as e:  # pragma: no cover - network dependent
        log.warning("tiktoken_unavailable_using_estimate", error=str(e))
        return None


def count_tokens(text: str) -> int:
    enc = _encoding()
    if enc is None:
        return max(1, len(text) // 4) if text else 0
    return len(enc.encode(text, disallowed_special=()))


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    enc = _encoding()
    if enc is None:
        return text[: max_tokens * 4]
    ids = enc.encode(text, disallowed_special=())
    return text if len(ids) <= max_tokens else enc.decode(ids[:max_tokens])
