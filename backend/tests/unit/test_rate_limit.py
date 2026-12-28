"""Unit tests for client-IP resolution, rate-limit keys, rules and limiters."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.config import Settings
from app.security.client_ip import resolve_client_ip
from app.security.rate_limit import (
    InMemoryRateLimiter,
    RedisRateLimiter,
    build_rate_limit_key,
    select_rate_limit_rule,
)

VALID_URL = "postgresql+psycopg://cifi:test-password@localhost:5432/cifi"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": VALID_URL,
        "environment": "test",
        "log_level": "INFO",
        "secret_key": "test-secret-key-for-settings-tests-only-32chars",
        # Ignore any REDIS_URL in the developer shell: limiter unit tests must
        # not touch shared Redis state.
        "redis_url": None,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


# --- client IP resolution ----------------------------------------------------


def test_forwarded_for_is_ignored_by_default() -> None:
    assert (
        resolve_client_ip(
            peer_host="203.0.113.10",
            forwarded_for="198.51.100.7",
            trusted_proxy_hops=0,
        )
        == "203.0.113.10"
    )


def test_forwarded_for_uses_trusted_hop_position() -> None:
    # One trusted proxy appends the connecting client as the right-most entry.
    assert (
        resolve_client_ip(
            peer_host="10.0.0.2",
            forwarded_for="spoofed, 198.51.100.7",
            trusted_proxy_hops=1,
        )
        == "198.51.100.7"
    )
    # Two proxies: "client, proxy1" -> client is second from the right.
    assert (
        resolve_client_ip(
            peer_host="10.0.0.3",
            forwarded_for="6.6.6.6, 198.51.100.7, 10.0.0.2",
            trusted_proxy_hops=2,
        )
        == "198.51.100.7"
    )


def test_caddy_plus_nginx_chain_resolves_real_client_ip() -> None:
    # Internet -> Caddy -> nginx -> FastAPI. Caddy records the real client
    # address and nginx appends Caddy's loopback peer; with two trusted hops
    # any client-supplied prefix entries to the left are ignored.
    forwarded_for = "6.6.6.6, 203.0.113.44, 127.0.0.1"
    assert (
        resolve_client_ip(
            peer_host="172.18.0.5",
            forwarded_for=forwarded_for,
            trusted_proxy_hops=2,
        )
        == "203.0.113.44"
    )
    # A single hop would instead select Caddy's peer address (nginx loopback).
    assert (
        resolve_client_ip(
            peer_host="172.18.0.5",
            forwarded_for=forwarded_for,
            trusted_proxy_hops=1,
        )
        == "127.0.0.1"
    )


def test_malformed_or_short_forwarded_for_falls_back_to_peer() -> None:
    assert (
        resolve_client_ip(
            peer_host="203.0.113.10",
            forwarded_for="not-an-ip",
            trusted_proxy_hops=1,
        )
        == "203.0.113.10"
    )
    assert (
        resolve_client_ip(
            peer_host="203.0.113.10",
            forwarded_for="198.51.100.7",
            trusted_proxy_hops=2,
        )
        == "203.0.113.10"
    )


def test_ipv6_is_normalised_and_non_ip_peer_is_sanitised() -> None:
    assert (
        resolve_client_ip(
            peer_host="2001:0db8:0000:0000:0000:0000:0000:0001",
            forwarded_for=None,
            trusted_proxy_hops=0,
        )
        == "2001:db8::1"
    )
    assert (
        resolve_client_ip(
            peer_host="bad host\nname",
            forwarded_for=None,
            trusted_proxy_hops=0,
        )
        == "badhostname"
    )
    assert resolve_client_ip(peer_host=None, forwarded_for=None, trusted_proxy_hops=0) is None


# --- rule selection and key derivation ---------------------------------------


def test_rule_selection_covers_auth_webhook_mutation_and_read() -> None:
    settings = _settings()
    assert (
        select_rate_limit_rule(
            method="GET",
            path="/api/v1/auth/github/login",
            api_v1_prefix="/api/v1",
            settings=settings,
        ).bucket
        == "auth"
    )
    assert (
        select_rate_limit_rule(
            method="POST",
            path="/api/v1/webhooks/github",
            api_v1_prefix="/api/v1",
            settings=settings,
        ).bucket
        == "webhook"
    )
    assert (
        select_rate_limit_rule(
            method="PATCH",
            path="/api/v1/repositories/abc",
            api_v1_prefix="/api/v1",
            settings=settings,
        ).bucket
        == "mutation"
    )
    assert (
        select_rate_limit_rule(
            method="GET",
            path="/api/v1/repositories/abc/runs",
            api_v1_prefix="/api/v1",
            settings=settings,
        ).bucket
        == "read"
    )
    assert (
        select_rate_limit_rule(
            method="GET",
            path="/health",
            api_v1_prefix="/api/v1",
            settings=settings,
        )
        is None
    )
    assert (
        select_rate_limit_rule(
            method="GET",
            path="/docs",
            api_v1_prefix="/api/v1",
            settings=settings,
        )
        is None
    )


def test_rule_selection_returns_none_when_disabled() -> None:
    settings = _settings(rate_limit_enabled=False)
    assert (
        select_rate_limit_rule(
            method="POST",
            path="/api/v1/auth/logout",
            api_v1_prefix="/api/v1",
            settings=settings,
        )
        is None
    )


def test_rate_limit_key_is_bounded_and_hides_identity() -> None:
    raw_session = "super-secret-session-token-value"
    key = build_rate_limit_key(
        prefix="cifi:ratelimit",
        bucket="mutation",
        identity=f"session:{raw_session}",
        secret_key="s" * 32,
    )
    assert raw_session not in key
    assert "203.0.113.10" not in key
    assert len(key) <= 128
    assert key == build_rate_limit_key(
        prefix="cifi:ratelimit",
        bucket="mutation",
        identity=f"session:{raw_session}",
        secret_key="s" * 32,
    )
    assert key != build_rate_limit_key(
        prefix="cifi:ratelimit",
        bucket="read",
        identity=f"session:{raw_session}",
        secret_key="s" * 32,
    )
    assert key != build_rate_limit_key(
        prefix="cifi:ratelimit",
        bucket="mutation",
        identity=f"session:{raw_session}",
        secret_key="t" * 32,
    )


def test_rate_limit_key_without_secret_still_hashes() -> None:
    key = build_rate_limit_key(
        prefix="cifi:ratelimit",
        bucket="auth",
        identity="ip:203.0.113.10",
        secret_key=None,
    )
    assert "203.0.113.10" not in key
    assert len(key) <= 128


# --- in-memory limiter -------------------------------------------------------


def test_in_memory_limiter_allows_then_blocks_and_resets() -> None:
    now = [100.0]
    limiter = InMemoryRateLimiter(clock=lambda: now[0])

    async def scenario():
        first = await limiter.check("k", limit=2, window_seconds=60)
        second = await limiter.check("k", limit=2, window_seconds=60)
        blocked = await limiter.check("k", limit=2, window_seconds=60)
        other = await limiter.check("other", limit=2, window_seconds=60)
        now[0] += 61
        reset = await limiter.check("k", limit=2, window_seconds=60)
        return first, second, blocked, other, reset

    first, second, blocked, other, reset = asyncio.run(scenario())
    assert first.allowed and first.remaining == 1
    assert second.allowed and second.remaining == 0
    assert not blocked.allowed
    assert blocked.remaining == 0
    assert blocked.retry_after == 60
    assert other.allowed
    assert reset.allowed
    assert reset.remaining == 1


def test_in_memory_limiter_evicts_keys_to_stay_bounded() -> None:
    limiter = InMemoryRateLimiter(max_keys=2, clock=lambda: 100.0)

    async def scenario():
        await limiter.check("a", limit=5, window_seconds=60)
        await limiter.check("b", limit=5, window_seconds=60)
        await limiter.check("c", limit=5, window_seconds=60)
        # "a" was evicted, so it starts a fresh window.
        return await limiter.check("a", limit=5, window_seconds=60)

    decision = asyncio.run(scenario())
    assert decision.allowed
    assert decision.remaining == 4


# --- Redis limiter (fake async client) --------------------------------------


class _FakeRedis:
    def __init__(self, results: list[Any]) -> None:
        self.results = list(results)
        self.calls: list[tuple[Any, ...]] = []
        self.closed = False

    async def eval(self, script: str, numkeys: int, key: str, window_ms: int) -> Any:
        self.calls.append((script, numkeys, key, window_ms))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def aclose(self) -> None:
        self.closed = True


def test_redis_limiter_parses_count_and_ttl() -> None:
    fake = _FakeRedis([[3, 5000], [4, 2500]])
    limiter = RedisRateLimiter(
        redis_url="redis://localhost:6379/0",
        client=fake,  # type: ignore[arg-type]
    )

    async def scenario():
        allowed = await limiter.check("k", limit=3, window_seconds=60)
        blocked = await limiter.check("k", limit=3, window_seconds=60)
        await limiter.aclose()
        return allowed, blocked

    allowed, blocked = asyncio.run(scenario())
    assert allowed.allowed and allowed.remaining == 0
    assert blocked.allowed is False
    assert blocked.retry_after == 3
    assert blocked.remaining == 0
    assert fake.calls[0][1:] == (1, "k", 60_000)
    assert fake.closed


def test_redis_limiter_falls_back_to_memory_on_backend_error() -> None:
    fake = _FakeRedis([RuntimeError("redis down"), RuntimeError("redis down")])
    fallback = InMemoryRateLimiter(clock=lambda: 100.0)
    limiter = RedisRateLimiter(
        redis_url="redis://localhost:6379/0",
        client=fake,  # type: ignore[arg-type]
        fallback=fallback,
        clock=lambda: 100.0,
    )

    async def scenario():
        first = await limiter.check("k", limit=1, window_seconds=60)
        second = await limiter.check("k", limit=1, window_seconds=60)
        return first, second

    first, second = asyncio.run(scenario())
    assert first.allowed
    assert not second.allowed
    assert len(fake.calls) == 2
