"""Structured logging (structlog) with request correlation and secret redaction."""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

import structlog

from app.core.config import get_settings

_SENSITIVE_KEYS = re.compile(r"(password|secret|token|authorization|api_key|apikey|cookie|auth_header)", re.I)
_BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.I)
_OPENAI_KEY = re.compile(r"sk-[A-Za-z0-9_\-]{10,}")


def _redact_value(v: Any) -> Any:
    if isinstance(v, str):
        return _OPENAI_KEY.sub("sk-***", _BEARER.sub(r"\1***", v))
    if isinstance(v, dict):
        return {k: ("***" if _SENSITIVE_KEYS.search(str(k)) else _redact_value(val)) for k, val in v.items()}
    if isinstance(v, (list, tuple)):
        return [_redact_value(x) for x in v]
    return v


def redact_processor(_logger: Any, _name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    return {
        k: ("***" if _SENSITIVE_KEYS.search(k) and k != "event" else _redact_value(v)) for k, v in event_dict.items()
    }


def configure_logging() -> None:
    s = get_settings()
    level = getattr(logging, s.log_level.upper(), logging.INFO)
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact_processor,
    ]
    renderer: Any = structlog.processors.JSONRenderer() if s.log_json else structlog.dev.ConsoleRenderer(colors=False)
    structlog.configure(
        processors=[*shared, structlog.processors.format_exc_info, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )
    logging.basicConfig(level=level, stream=sys.stdout, format="%(message)s")
    for noisy in ("httpx", "httpcore", "botocore", "urllib3", "openai._base_client"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
