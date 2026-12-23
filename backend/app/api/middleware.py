"""Cross-cutting HTTP middleware.

Implemented as pure ASGI middleware rather than Starlette's
``BaseHTTPMiddleware``: it avoids the well-known streaming/background-task
issues of the wrapper class and adds negligible overhead per request.

Ordering (outermost first, see ``register_middleware``):
1. ``RequestIDMiddleware`` - every response, including errors, carries an id.
2. ``BodySizeLimitMiddleware`` - reject oversized payloads before parsing.
3. ``SecurityHeadersMiddleware`` - attach headers to every response.
"""

from __future__ import annotations

import json
import logging
import re
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.request_context import request_id_var
from app.security.csrf import csrf_tokens_match, derive_csrf_token

logger = logging.getLogger(__name__)

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


async def _send_json_error(send: Send, status_code: int, code: str, message: str) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class RequestIDMiddleware:
    """Accept a well-formed ``X-Request-ID`` or generate one; echo it back.

    Client-supplied ids are validated so they cannot inject newlines into logs
    or response headers.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get("x-request-id")
        request_id = (
            incoming if incoming and _REQUEST_ID_PATTERN.fullmatch(incoming) else uuid.uuid4().hex
        )
        token = request_id_var.set(request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            request_id_var.reset(token)


class BodySizeLimitMiddleware:
    """Reject request bodies larger than ``max_bytes`` with 413.

    Checks ``Content-Length`` first (cheap), then counts actual bytes for
    chunked bodies so a missing or lying header cannot bypass the limit.
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_length = Headers(scope=scope).get("content-length")
        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                declared = self.max_bytes + 1
            if declared > self.max_bytes:
                await self._reject(send)
                return

        received = 0
        response_started = False
        rejected = False

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _BodyTooLarge:
            if not response_started:
                rejected = True
                await self._reject(send)
        if rejected:
            logger.info("Rejected request body over %s bytes", self.max_bytes)

    async def _reject(self, send: Send) -> None:
        await _send_json_error(send, 413, "payload_too_large", "Request body is too large.")


class _BodyTooLarge(Exception):
    pass


class SecurityHeadersMiddleware:
    """Attach defensive response headers to every response.

    CSP is ``default-src 'none'`` for API responses. Swagger UI and ReDoc need
    inline scripts/styles, so they are excluded - the docs pages are optional
    and disabled in production by default.
    """

    _BASE_HEADERS = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
        "Cross-Origin-Opener-Policy": "same-origin",
    }
    _DOCS_PATHS = ("/docs", "/redoc")
    _API_CSP = "default-src 'none'; frame-ancestors 'none'"

    def __init__(self, app: ASGIApp, *, hsts: bool = False) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self._BASE_HEADERS.items():
                    headers.setdefault(name, value)
                if not path.startswith(self._DOCS_PATHS):
                    headers.setdefault("Content-Security-Policy", self._API_CSP)
                if self.hsts:
                    headers.setdefault(
                        "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
                    )
            await send(message)

        await self.app(scope, receive, send_with_headers)


class CSRFMiddleware:
    """Require a per-session CSRF header on cookie-authenticated mutations.

    GET/HEAD/OPTIONS are safe. Unsafe methods are checked only when a session
    cookie is present; unauthenticated calls still fail with 401 from the auth
    dependency, and the GitHub webhook uses HMAC (no session cookie) instead.
    Rejections use the standard error envelope and never log token values.
    """

    _SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
    _EXEMPT_PATHS = frozenset({"/api/v1/webhooks/github"})

    def __init__(
        self,
        app: ASGIApp,
        *,
        session_cookie_name: str,
        secret_key: str | None,
    ) -> None:
        self.app = app
        self.session_cookie_name = session_cookie_name
        self.secret_key = secret_key

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = scope.get("method", "GET").upper()
        path = scope.get("path", "")
        if method in self._SAFE_METHODS or path in self._EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        session_token = headers.get("cookie")
        raw_session = _cookie_value(session_token, self.session_cookie_name)
        if not raw_session:
            await self.app(scope, receive, send)
            return
        supplied = headers.get("x-csrf-token", "")
        if self.secret_key and supplied:
            expected = derive_csrf_token(raw_session, secret_key=self.secret_key)
            if csrf_tokens_match(expected, supplied):
                await self.app(scope, receive, send)
                return
        await _send_json_error(send, 403, "csrf_failed", "CSRF validation failed.")


def _cookie_value(cookie_header: str | None, name: str) -> str | None:
    if not cookie_header:
        return None
    for part in cookie_header.split(";"):
        key, sep, value = part.strip().partition("=")
        if sep and key == name and value:
            return value
    return None


def register_middleware(
    app,
    *,
    max_body_bytes: int,
    hsts: bool,
    cors_origins: list[str] | None = None,
    session_cookie_name: str = "cifi_session",
    csrf_secret_key: str | None = None,
) -> None:
    """Register middleware in a deterministic order.

    Starlette wraps in reverse order of registration, so the last added is the
    outermost layer: RequestID -> SecurityHeaders -> CORS -> CSRF ->
    BodySizeLimit -> app.
    Security headers and the request id therefore also cover 413 responses, and
    CORS headers cover every response a browser can receive.
    """
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=max_body_bytes)
    app.add_middleware(
        CSRFMiddleware,
        session_cookie_name=session_cookie_name,
        secret_key=csrf_secret_key,
    )
    if cors_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "Authorization", "X-Request-ID", "X-CSRF-Token"],
            expose_headers=["X-Request-ID", "X-CSRF-Token"],
            max_age=600,
        )
    app.add_middleware(SecurityHeadersMiddleware, hsts=hsts)
    app.add_middleware(RequestIDMiddleware)
