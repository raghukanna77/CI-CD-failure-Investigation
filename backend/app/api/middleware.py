"""Cross-cutting HTTP middleware.

Implemented as pure ASGI middleware rather than Starlette's
``BaseHTTPMiddleware``: it avoids the well-known streaming/background-task
issues of the wrapper class and adds negligible overhead per request.

Ordering (outermost first, see ``register_middleware``):
1. ``RequestIDMiddleware`` - every response, including errors, carries an id.
2. ``RequestObservabilityMiddleware`` - structured access logs and bounded
   Prometheus HTTP metrics (health/metrics probes excluded from log noise).
3. ``SecurityHeadersMiddleware`` - attach headers to every response.
4. CORS - allowed origins receive CORS headers on all responses including 429.
5. ``RateLimitMiddleware`` - abuse limits on auth/webhook/mutating endpoints.
6. ``CSRFMiddleware`` - reject cookie-authenticated unsafe requests without a
   valid per-session CSRF header.
7. ``BodySizeLimitMiddleware`` - reject oversized payloads before parsing.
"""

from __future__ import annotations

import json
import logging
import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.logging import log_event
from app.core.metrics import (
    dec_http_in_flight,
    inc_http_in_flight,
    normalise_http_method,
    normalise_http_route,
    observe_http_request,
    record_rate_limit_backend_error,
    record_rate_limit_rejection,
)
from app.core.request_context import (
    new_request_id,
    normalise_request_id,
    request_id_var,
)
from app.security.client_ip import resolve_client_ip_from_scope
from app.security.csrf import csrf_tokens_match, derive_csrf_token
from app.security.rate_limit import (
    RateLimiter,
    build_rate_limit_key,
    select_rate_limit_rule,
)

logger = logging.getLogger(__name__)


async def _send_json_error(
    send: Send,
    status_code: int,
    code: str,
    message: str,
    *,
    headers: dict[str, str] | None = None,
) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    response_headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    if headers:
        response_headers.extend(
            (name.lower().encode("latin-1"), value.encode("latin-1"))
            for name, value in headers.items()
        )
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": response_headers,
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
        request_id = normalise_request_id(incoming) or new_request_id()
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


class RequestObservabilityMiddleware:
    """Emit one structured access log and bounded HTTP metrics per request.

    Health/readiness probes and the metrics scrape endpoint are skipped so they
    do not drown operational logs or inflate request counters. Labels use the
    matched route template (never raw ids/paths), a normalised method and the
    status code; no query strings, headers, IPs or user ids are logged.
    """

    _SKIP_PATHS = frozenset({"/health", "/health/ready", "/metrics"})

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path", "") in self._SKIP_PATHS:
            await self.app(scope, receive, send)
            return

        method = normalise_http_method(scope.get("method", "GET"))
        status_code: int | None = None
        started = time.perf_counter()
        inc_http_in_flight()

        async def capture_status(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, capture_status)
        except Exception:
            if status_code is None:
                status_code = 500
            raise
        finally:
            duration_seconds = max(0.0, time.perf_counter() - started)
            final_status = status_code if status_code is not None else 500
            route = self._route_label(scope)
            dec_http_in_flight()
            observe_http_request(
                method=method,
                route=route,
                status=final_status,
                duration_seconds=duration_seconds,
            )
            log_event(
                logger,
                logging.INFO,
                "http.request.completed",
                method=method,
                route=route,
                status=final_status,
                duration_ms=round(duration_seconds * 1000, 2),
            )

    @staticmethod
    def _route_label(scope: Scope) -> str:
        route = scope.get("route")
        route_path = getattr(route, "path", None)
        if isinstance(route_path, str) and route_path:
            return normalise_http_route(route_path)
        return "unmatched"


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


class RateLimitMiddleware:
    """Reject abusive request rates with ``429 rate_limited``.

    Every bucket is keyed by the resolved client IP. Session-cookie-derived
    keys were rejected because a client can present arbitrary cookie values to
    mint unlimited fresh buckets; IP keying keeps limits enforceable before
    authentication and keeps Redis cardinality bounded by client addresses.
    Raw IPs are hashed/HMACed before reaching the limiter. ``Retry-After``
    tells clients when the current window resets.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        settings: Settings,
        limiter: RateLimiter,
    ) -> None:
        self.app = app
        self.settings = settings
        self.limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = scope.get("method", "GET").upper()
        path = scope.get("path", "")
        rule = select_rate_limit_rule(
            method=method,
            path=path,
            api_v1_prefix=self.settings.api_v1_prefix,
            settings=self.settings,
        )
        if rule is None:
            await self.app(scope, receive, send)
            return

        client_ip = resolve_client_ip_from_scope(
            scope,
            trusted_proxy_hops=self.settings.rate_limit_trusted_proxy_hops,
        )
        identity = f"ip:{client_ip or 'unknown'}"
        secret_key = (
            self.settings.secret_key.get_secret_value()
            if self.settings.secret_key and self.settings.secret_key.get_secret_value()
            else None
        )
        key = build_rate_limit_key(
            prefix=self.settings.rate_limit_key_prefix,
            bucket=rule.bucket,
            identity=identity,
            secret_key=secret_key,
        )
        try:
            decision = await self.limiter.check(
                key,
                limit=rule.limit,
                window_seconds=self.settings.rate_limit_window_seconds,
            )
        except Exception as exc:  # defence in depth: limiter failure is not an outage
            record_rate_limit_backend_error("middleware")
            logger.warning(
                "Rate limiter raised unexpectedly; allowing request (%s)",
                type(exc).__name__,
            )
            await self.app(scope, receive, send)
            return
        if not decision.allowed:
            record_rate_limit_rejection(rule.bucket)
            logger.info(
                "Rate limit exceeded (bucket=%s)",
                rule.bucket,
                extra={"event": "rate_limit.rejected", "bucket": rule.bucket},
            )
            await _send_json_error(
                send,
                429,
                "rate_limited",
                "Too many requests. Please try again later.",
                headers={
                    "Retry-After": str(decision.retry_after),
                    "X-RateLimit-Limit": str(decision.limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
            return
        await self.app(scope, receive, send)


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
    settings: Settings,
    rate_limiter: RateLimiter,
) -> None:
    """Register middleware in a deterministic order.

    Starlette wraps in reverse order of registration, so the last added is the
    outermost layer: RequestID -> RequestObservability -> SecurityHeaders ->
    CORS -> RateLimit -> CSRF -> BodySizeLimit -> app.
    Security headers, request id and CORS therefore also cover 429/413
    responses, and rate limiting runs before CSRF and body parsing so abusive
    traffic is rejected cheaply.
    """
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    app.add_middleware(
        CSRFMiddleware,
        session_cookie_name=settings.session_cookie_name,
        secret_key=(
            settings.secret_key.get_secret_value()
            if settings.secret_key and settings.secret_key.get_secret_value()
            else None
        ),
    )
    app.add_middleware(
        RateLimitMiddleware,
        settings=settings,
        limiter=rate_limiter,
    )
    cors_origins = settings.cors_allow_origins
    if cors_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Content-Type", "Authorization", "X-Request-ID", "X-CSRF-Token"],
            expose_headers=[
                "X-Request-ID",
                "X-CSRF-Token",
                "Retry-After",
                "X-RateLimit-Limit",
                "X-RateLimit-Remaining",
            ],
            max_age=600,
        )
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.hsts_enabled)
    app.add_middleware(RequestObservabilityMiddleware)
    app.add_middleware(RequestIDMiddleware)
