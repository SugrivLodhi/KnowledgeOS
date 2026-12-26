"""Centralized application errors rendered as RFC 7807-style problem documents."""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = structlog.get_logger(__name__)


class AppError(Exception):
    status_code: int = 400
    code: str = "bad_request"
    title: str = "Bad request"

    def __init__(self, detail: str | None = None, *, code: str | None = None, extra: dict[str, Any] | None = None):
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        if code:
            self.code = code
        self.extra = extra or {}


class NotFoundError(AppError):
    status_code, code, title = 404, "not_found", "Not found"


class AuthenticationError(AppError):
    status_code, code, title = 401, "unauthenticated", "Authentication required"


class PermissionDeniedError(AppError):
    status_code, code, title = 403, "forbidden", "Permission denied"


class ConflictError(AppError):
    status_code, code, title = 409, "conflict", "Conflict"


class ValidationFailedError(AppError):
    status_code, code, title = 422, "validation_error", "Validation failed"


class PaymentRequiredError(AppError):
    """The organization's plan does not include this feature or has no capacity left."""

    status_code, code, title = 402, "plan_upgrade_required", "Plan upgrade required"


class RateLimitedError(AppError):
    status_code, code, title = 429, "rate_limited", "Too many requests"


class QuotaExceededError(AppError):
    status_code, code, title = 429, "quota_exceeded", "Quota exceeded"


class PayloadTooLargeError(AppError):
    status_code, code, title = 413, "payload_too_large", "Payload too large"


class UpstreamError(AppError):
    status_code, code, title = 502, "upstream_error", "Upstream service error"


def _problem(
    request: Request, status: int, code: str, title: str, detail: Any, extra: dict[str, Any] | None = None
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": f"https://knowledgeos.dev/errors/{code}",
        "title": title,
        "status": status,
        "detail": detail,
        "code": code,
        "request_id": getattr(request.state, "request_id", None),
    }
    if extra:
        body.update(extra)
    headers = {}
    if status == 429 and extra and "retry_after" in extra:
        headers["Retry-After"] = str(extra["retry_after"])
    return JSONResponse(status_code=status, content=body, headers=headers)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        if exc.status_code >= 500:
            log.error("app_error", code=exc.code, detail=exc.detail)
        return _problem(request, exc.status_code, exc.code, exc.title, exc.detail, exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
        return _problem(
            request, 422, "validation_error", "Validation failed", "Request validation failed", {"errors": errors}
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _problem(request, exc.status_code, "http_error", "HTTP error", exc.detail)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error", error_type=type(exc).__name__)
        return _problem(request, 500, "internal_error", "Internal server error", "An unexpected error occurred")
