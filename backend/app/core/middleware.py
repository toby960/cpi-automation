"""Request-ID, request-logging, and last-resort error middleware (pure ASGI, so it
also covers responses produced by exception handlers)."""

from __future__ import annotations

import logging
import re
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response
from app.core.logging import request_id_var

logger = logging.getLogger("app.request")

REQUEST_ID_HEADER = "x-request-id"
# Accept a caller-supplied ID only if it is short and made of safe characters,
# so it cannot be used for log injection.
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

# Baseline headers for every API response (an endpoint may set a stricter one itself, e.g.
# the document preview's sandboxed CSP). The SPA's own CSP belongs on the static host; see
# docs/SECURITY_AND_PRIVACY.md.
SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
)
HSTS = (b"strict-transport-security", b"max-age=31536000; includeSubDomains")


def _incoming_request_id(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == REQUEST_ID_HEADER.encode():
            candidate = value.decode("latin-1")
            return candidate if _VALID_REQUEST_ID.match(candidate) else None
    return None


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp, *, hsts: bool = False) -> None:
        self.app = app
        self.extra_headers = (*SECURITY_HEADERS, HSTS) if hsts else SECURITY_HEADERS

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _incoming_request_id(scope) or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                if str(scope.get("path", "")).endswith("/docs"):
                    present.add(b"content-security-policy")  # Swagger UI needs its scripts
                headers.extend(h for h in self.extra_headers if h[0] not in present)
                headers.append((REQUEST_ID_HEADER.encode(), request_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            # Handled here rather than by Starlette's outermost error middleware so the
            # 500 response and the log line still carry the request ID.
            logger.exception("unhandled_error")
            if response_started:
                raise
            response = error_response(500, "internal_error", "An unexpected error occurred")
            await response(scope, receive, send_wrapper)
        finally:
            logger.info(
                "request",
                extra={
                    "method": scope.get("method"),
                    "path": scope.get("path"),
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )
            request_id_var.reset(token)


# --- Input guard ---------------------------------------------------------------------------------

# JSON bodies above this size are refused before parsing (QA SEC-15). Uploads are multipart and
# have their own limits (DOCUMENT_MAX_UPLOAD_MB, 1 MB per text field).
MAX_JSON_BODY_BYTES = 1024 * 1024
# A JSON "\u0000" escape that is not itself escaped ("\\u0000" is a literal backslash + text).
_JSON_NUL_ESCAPE = re.compile(rb"(?<!\\)(?:\\\\)*\\u0000")
_FORM_TYPES = (b"multipart/", b"application/x-www-form-urlencoded")


def _header(scope: Scope, name: bytes) -> bytes:
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return bytes(value)
    return b""


class RequestGuardMiddleware:
    """Refuses input PostgreSQL cannot store or that is unreasonably large, with a clean 4xx
    instead of a 500 from deep inside a handler (QA PROC-05, SEC-09, SEC-15):

    * NUL characters in the path or query string, or in a JSON body (raw or ``\\u0000``): 422.
    * Non-form request bodies larger than ``max_body_bytes``: 413.
    """

    def __init__(self, app: ASGIApp, *, max_body_bytes: int = MAX_JSON_BODY_BYTES) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        query = bytes(scope.get("query_string", b""))
        if b"\x00" in query or b"%00" in query or "\x00" in str(scope.get("path", "")):
            await self._reject(scope, receive, send, 422)
            return
        if _header(scope, b"content-type").lower().startswith(_FORM_TYPES):
            await self.app(scope, receive, send)
            return
        declared = _header(scope, b"content-length")
        if declared.isdigit() and int(declared) > self.max_body_bytes:
            await self._reject(scope, receive, send, 413)
            return

        chunks: list[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_body_bytes:
                await self._reject(scope, receive, send, 413)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        if b"\x00" in body or (b"\\u0000" in body and _JSON_NUL_ESCAPE.search(body)):
            await self._reject(scope, receive, send, 422)
            return

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send, status: int) -> None:
        if status == 413:
            response = error_response(
                413, "payload_too_large", "The request body is too large for this endpoint"
            )
        else:
            response = error_response(
                422, "validation_error", "Text must not contain NUL (0x00) characters"
            )
        await response(scope, receive, send)
