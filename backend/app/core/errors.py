"""Consistent error envelope and exception handlers.

Every error response has the shape::

    {"error": {"code": "...", "message": "...", "request_id": "...", "details": ...}}

Internal exception text, stack traces, and database errors are never returned
to the client; they are logged server-side against the request ID.
"""

from __future__ import annotations

import logging
from decimal import InvalidOperation
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_var

logger = logging.getLogger("app.errors")


class AppError(Exception):
    """Base class for expected, client-safe application errors."""

    status_code: int = 400
    code: str = "bad_request"

    def __init__(self, message: str, *, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class PermissionDeniedError(AppError):
    status_code = 403
    code = "permission_denied"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "service_unavailable"


_HTTP_STATUS_CODES = {
    400: "bad_request",
    401: "unauthenticated",
    403: "permission_denied",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    429: "rate_limited",
}


def error_response(status_code: int, code: str, message: str, details: Any = None) -> JSONResponse:
    body: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": request_id_var.get(),
    }
    if details is not None:
        body["details"] = details
    return JSONResponse(status_code=status_code, content={"error": jsonable_encoder(body)})


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    err = cast(AppError, exc)
    return error_response(err.status_code, err.code, err.message, err.details)


async def _http_error_handler(_: Request, exc: Exception) -> JSONResponse:
    err = cast(StarletteHTTPException, exc)
    code = _HTTP_STATUS_CODES.get(err.status_code, "http_error")
    message = err.detail if isinstance(err.detail, str) else code.replace("_", " ")
    return error_response(err.status_code, code, message)


async def _validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    err = cast(RequestValidationError, exc)
    # Return field locations and messages only — not the submitted input values,
    # which may contain sensitive data.
    details = [
        {"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
        for e in err.errors()
    ]
    return error_response(422, "validation_error", "Request validation failed", details)


# Safety nets for input the endpoint-level validation did not catch (QA SEC-09, PROC-04,
# INV-11, APR-01). The database is the last line of defence; its refusal of a value is the
# client's error, not a server fault. The message never contains driver/constraint text.
_INTEGRITY_ERRORS = {
    "23503": (422, "invalid_reference", "A referenced record does not exist"),
    "23505": (409, "conflict", "This record conflicts with an existing one"),
    "23514": (422, "validation_error", "A value is outside the allowed range"),
    "23502": (422, "validation_error", "A required value is missing"),
}


async def _data_error_handler(_: Request, exc: Exception) -> JSONResponse:
    # Numeric overflow, integer out of range, NUL bytes in text, invalid text representation.
    logger.warning("database_rejected_value", extra={"error_type": type(exc).__name__})
    return error_response(
        422, "validation_error", "A value is too large, malformed or contains invalid characters"
    )


async def _integrity_error_handler(_: Request, exc: Exception) -> JSONResponse:
    sqlstate = getattr(cast(IntegrityError, exc).orig, "sqlstate", None)
    mapped = _INTEGRITY_ERRORS.get(str(sqlstate))
    if mapped is None:
        raise exc  # RequestContextMiddleware logs it and answers with the generic 500
    logger.warning("database_integrity_refusal", extra={"sqlstate": sqlstate})
    return error_response(*mapped)


# Concurrency refusals from PostgreSQL: the request lost a race and can simply be retried.
_RETRYABLE_SQLSTATES = {
    "40P01": "deadlock",
    "40001": "serialization_failure",
    "55P03": "lock_timeout",
}


async def _operational_error_handler(_: Request, exc: Exception) -> JSONResponse:
    sqlstate = str(getattr(cast(OperationalError, exc).orig, "sqlstate", ""))
    if sqlstate in _RETRYABLE_SQLSTATES:
        logger.warning("database_conflict", extra={"reason": _RETRYABLE_SQLSTATES[sqlstate]})
        return error_response(
            409, "concurrent_update", "Someone else changed this at the same moment. Please retry."
        )
    raise exc  # connection loss etc.: RequestContextMiddleware answers with the generic 500


async def _decimal_error_handler(_: Request, exc: Exception) -> JSONResponse:
    # decimal.InvalidOperation only arises from converting client-supplied text to Decimal.
    logger.warning("invalid_decimal_input")
    return error_response(422, "validation_error", "A numeric value is not a valid decimal number")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(DataError, _data_error_handler)
    app.add_exception_handler(IntegrityError, _integrity_error_handler)
    app.add_exception_handler(InvalidOperation, _decimal_error_handler)
    app.add_exception_handler(OperationalError, _operational_error_handler)
    # Unhandled exceptions are converted to a 500 envelope by RequestContextMiddleware.
