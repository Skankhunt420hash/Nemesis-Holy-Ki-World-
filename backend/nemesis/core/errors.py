"""Structured, safe error responses.

Every error returned by the API has the shape::

    {"error": {"code": "...", "message": "...", "request_id": "...", "details": ...}}

Internal exception details are logged but never returned to clients.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from nemesis.core.logging import request_id_var

logger = logging.getLogger("nemesis.errors")


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, details: Any = None, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details
        if code:
            self.code = code


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class AuthenticationError(AppError):
    status_code = 401
    code = "not_authenticated"


class PermissionDeniedError(AppError):
    status_code = 403
    code = "permission_denied"


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"


class InvalidTransitionError(AppError):
    status_code = 409
    code = "invalid_transition"


class LimitExceededError(AppError):
    status_code = 422
    code = "limit_exceeded"


class FeatureDisabledError(AppError):
    status_code = 403
    code = "feature_disabled"


def _body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    body: dict[str, Any] = {"code": code, "message": message, "request_id": request_id_var.get()}
    if details is not None:
        body["details"] = details
    return {"error": body}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(_body(exc.code, exc.message, exc.details), status_code=exc.status_code, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"loc": list(err.get("loc", [])), "msg": err.get("msg"), "type": err.get("type")}
            for err in exc.errors()
        ]
        return JSONResponse(_body("validation_error", "Request validation failed", details), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        message = exc.detail if isinstance(exc.detail, str) else "HTTP error"
        return JSONResponse(_body(code, message), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error", extra={"error_type": type(exc).__name__})
        _record_system_error(exc)
        return JSONResponse(_body("internal_error", "An internal error occurred"), status_code=500)


def _record_system_error(exc: Exception) -> None:
    """Persist a system.error event in its own transaction (best effort)."""
    try:
        from nemesis.core.database import session_scope
        from nemesis.events.service import EventSeverity, EventType, record_event

        with session_scope() as session:
            record_event(
                session,
                EventType.SYSTEM_ERROR,
                severity=EventSeverity.ERROR,
                payload={"error_type": type(exc).__name__, "request_id": request_id_var.get()},
            )
    except Exception:  # pragma: no cover - must never raise from the error handler
        logger.exception("failed_to_record_system_error")
