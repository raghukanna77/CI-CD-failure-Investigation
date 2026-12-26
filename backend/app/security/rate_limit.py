"""Rate limiting primitives.

Design
------
* Fixed-window counters keyed by a digest of ``bucket + client identity``.
  Raw session cookies and IP addresses never become Redis keys or log fields.
* Redis is used when ``REDIS_URL`` is configured (production always has it for
  Celery); an atomic Lua script increments the counter and sets the TTL in one
  round trip. Without Redis (local/test) a bounded in-process limiter is used.
* If Redis fails at runtime, the limiter logs a bounded warning and falls back
  to the in-process limiter so the API stays available without silently
  dropping all abuse protection. In-process limits are per worker process.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from redis.asyncio import Redis

from app.core.config import Settings
from app.core.metrics import record_rate_limit_backend_error

logger = logging.getLogger(__name__)

_INCR_WINDOW_SCRIPT = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
  redis.call("PEXPIRE", KEYS[1], ARGV[1])
end
local ttl = redis.call("PTTL", KEYS[1])
if ttl < 0 then
  redis.call("PEXPIRE", KEYS[1], ARGV[1])
  ttl = tonumber(ARGV[1])
end
return {current, ttl}
"""


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


@dataclass(frozen=True)
class RateLimitRule:
    bucket: str
    limit: int


class RateLimiter(Protocol):
    async def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision: ...

    async def aclose(self) -> None: ...


def select_rate_limit_rule(
    *,
    method: str,
    path: str,
    api_v1_prefix: str,
    settings: Settings,
) -> RateLimitRule | None:
    """Map a request to a rate-limit bucket, or ``None`` when unlimited.

    Buckets: unauthenticated GitHub webhook, all auth endpoints (login,
    callback, logout, csrf, me), mutating API requests (POST/PUT/PATCH/DELETE
    under ``/api/v1``) and read-only API requests under ``/api/v1``. Health
    probes and docs are not limited here.
    """
    if not settings.rate_limit_enabled:
        return None
    base = api_v1_prefix.rstrip("/")
    upper = method.upper()
    if path == f"{base}/webhooks/github" and upper == "POST":
        return RateLimitRule(bucket="webhook", limit=settings.rate_limit_webhook_requests)
    if path == f"{base}/auth" or path.startswith(f"{base}/auth/"):
        return RateLimitRule(bucket="auth", limit=settings.rate_limit_auth_requests)
    if not path.startswith(f"{base}/"):
        return None
    if upper in {"POST", "PUT", "PATCH", "DELETE"}:
        return RateLimitRule(bucket="mutation", limit=settings.rate_limit_mutation_requests)
    if upper in {"GET", "HEAD", "OPTIONS"}:
        return RateLimitRule(bucket="read", limit=settings.rate_limit_read_requests)
    return None


def build_rate_limit_key(
    *,
    prefix: str,
    bucket: str,
    identity: str,
    secret_key: str | None,
) -> str:
    """Return a bounded, non-reversible counter key."""
    payload = f"ratelimit:{bucket}:{identity}".encode()
    if secret_key:
        digest = hmac.new(secret_key.encode(), payload, hashlib.sha256).hexdigest()
    else:
        digest = hashlib.sha256(payload).hexdigest()
    return f"{prefix}:{bucket}:{digest}"


class InMemoryRateLimiter:
    """Bounded fixed-window limiter for local/test runs and Redis fallback."""

    def __init__(
        self,
        *,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._entries: OrderedDict[str, tuple[int, float]] = OrderedDict()
        self._max_keys = max_keys
        self._clock = clock

    async def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        now = self._clock()
        entry = self._entries.get(key)
        if entry is None or entry[1] <= now:
            if entry is None and len(self._entries) >= self._max_keys:
                self._evict(now)
            count = 1
            reset_at = now + window_seconds
            self._entries[key] = (count, reset_at)
            self._entries.move_to_end(key)
        else:
            count, reset_at = entry
            count += 1
            self._entries[key] = (count, reset_at)
        retry_after = max(1, math.ceil(reset_at - now))
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(0, limit - count),
            retry_after=retry_after,
        )

    def _evict(self, now: float) -> None:
        expired = [key for key, (_count, reset_at) in self._entries.items() if reset_at <= now]
        for key in expired:
            del self._entries[key]
        if len(self._entries) >= self._max_keys:
            # Drop the oldest inserted key (bounded memory; cannot be used to
            # exhaust process memory with unique spoofed keys).
            self._entries.popitem(last=False)

    async def aclose(self) -> None:
        return None


class RedisRateLimiter:
    """Atomic fixed-window limiter backed by Redis, with local fallback."""

    def __init__(
        self,
        *,
        redis_url: str,
        fallback: InMemoryRateLimiter | None = None,
        client: Redis | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client: Any = client or Redis.from_url(
            redis_url,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
            decode_responses=False,
        )
        self._fallback = fallback or InMemoryRateLimiter(clock=clock)
        self._clock = clock
        self._last_error_log = 0.0

    async def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        window_ms = window_seconds * 1000
        try:
            result = await self._client.eval(_INCR_WINDOW_SCRIPT, 1, key, window_ms)
            count = int(result[0])
            ttl_ms = int(result[1])
        except Exception as exc:
            record_rate_limit_backend_error("redis")
            now = self._clock()
            if now - self._last_error_log >= 60:
                self._last_error_log = now
                logger.warning(
                    "Rate limiter backend unavailable; using in-process fallback (%s)",
                    type(exc).__name__,
                )
            return await self._fallback.check(key, limit=limit, window_seconds=window_seconds)
        retry_after = max(1, math.ceil(max(ttl_ms, 0) / 1000))
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(0, limit - count),
            retry_after=retry_after,
        )

    async def aclose(self) -> None:
        await self._client.aclose()


def build_rate_limiter(settings: Settings) -> RateLimiter:
    """Create the process limiter: Redis when configured, else in-process."""
    redis_url = settings.redis_url_value
    if redis_url:
        return RedisRateLimiter(redis_url=redis_url)
    return InMemoryRateLimiter()
