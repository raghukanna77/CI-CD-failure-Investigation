"""Integration tests for the rate-limit middleware (in-process limiter)."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.security.csrf import derive_csrf_token

VALID_URL = "postgresql+psycopg://cifi:test-password@localhost:5432/cifi"
SECRET_KEY = "test-secret-key-for-settings-tests-only-32chars"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": VALID_URL,
        "environment": "test",
        "log_level": "INFO",
        "secret_key": SECRET_KEY,
        # Keep tests hermetic: never reuse shared Redis counters from a shell
        # REDIS_URL or an earlier run.
        "redis_url": None,
        "rate_limit_enabled": True,
        "rate_limit_window_seconds": 60,
        "rate_limit_auth_requests": 2,
        "rate_limit_mutation_requests": 2,
        "rate_limit_read_requests": 2,
        "rate_limit_webhook_requests": 2,
        "rate_limit_trusted_proxy_hops": 0,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def _app(settings: Settings) -> FastAPI:
    app = create_app(settings)

    @app.post("/api/v1/test/mutation")
    def test_mutation() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/v1/test/read")
    def test_read() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/v1/auth/test")
    def test_auth() -> dict[str, bool]:
        return {"ok": True}

    return app


def _client(settings: Settings) -> TestClient:
    return TestClient(_app(settings))


def test_auth_bucket_returns_429_envelope_and_headers() -> None:
    with _client(_settings()) as client:
        first = client.get("/api/v1/auth/test")
        second = client.get("/api/v1/auth/test")
        limited = client.get("/api/v1/auth/test", headers={"X-Request-ID": "req-rate-limit"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert limited.status_code == 429
    assert limited.json() == {
        "error": {
            "code": "rate_limited",
            "message": "Too many requests. Please try again later.",
        }
    }
    assert int(limited.headers["retry-after"]) >= 1
    assert limited.headers["x-ratelimit-limit"] == "2"
    assert limited.headers["x-ratelimit-remaining"] == "0"
    assert limited.headers["x-request-id"] == "req-rate-limit"
    assert limited.headers["x-content-type-options"] == "nosniff"
    assert (
        limited.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    )


def test_buckets_are_independent() -> None:
    with _client(_settings()) as client:
        assert client.get("/api/v1/auth/test").status_code == 200
        assert client.get("/api/v1/auth/test").status_code == 200
        assert client.get("/api/v1/auth/test").status_code == 429

        assert client.get("/api/v1/test/read").status_code == 200
        assert client.post("/api/v1/test/mutation").status_code == 200


def test_mutation_and_read_buckets_are_limited() -> None:
    with _client(_settings()) as client:
        assert client.post("/api/v1/test/mutation").status_code == 200
        assert client.post("/api/v1/test/mutation").status_code == 200
        assert client.post("/api/v1/test/mutation").status_code == 429

        assert client.get("/api/v1/test/read").status_code == 200
        assert client.get("/api/v1/test/read").status_code == 200
        assert client.get("/api/v1/test/read").status_code == 429


def test_webhook_bucket_is_limited_before_signature_checks() -> None:
    with _client(_settings()) as client:
        for _ in range(2):
            response = client.post("/api/v1/webhooks/github", content=b"{}")
            assert response.status_code != 429
        limited = client.post("/api/v1/webhooks/github", content=b"{}")

    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"


def test_rate_limit_still_returns_cors_headers() -> None:
    settings = _settings(
        rate_limit_auth_requests=1,
        cors_allow_origins=["http://localhost:5173"],
    )
    headers = {"Origin": "http://localhost:5173"}
    with _client(settings) as client:
        assert client.get("/api/v1/auth/test", headers=headers).status_code == 200
        limited = client.get("/api/v1/auth/test", headers=headers)

    assert limited.status_code == 429
    assert limited.headers["access-control-allow-origin"] == "http://localhost:5173"
    exposed = limited.headers["access-control-expose-headers"].lower()
    assert "retry-after" in exposed
    assert "x-ratelimit-limit" in exposed


def test_rotating_session_cookies_cannot_bypass_ip_limit() -> None:
    settings = _settings(rate_limit_mutation_requests=1, rate_limit_read_requests=1)
    token_a = "session-token-a"
    token_b = "session-token-b"
    csrf_a = derive_csrf_token(token_a, secret_key=SECRET_KEY)
    csrf_b = derive_csrf_token(token_b, secret_key=SECRET_KEY)
    headers_a = {"Cookie": f"cifi_session={token_a}", "X-CSRF-Token": csrf_a}
    headers_b = {"Cookie": f"cifi_session={token_b}", "X-CSRF-Token": csrf_b}
    with _client(settings) as client:
        first = client.post("/api/v1/test/mutation", headers=headers_a)
        blocked = client.post("/api/v1/test/mutation", headers=headers_b)
        read_first = client.get("/api/v1/test/read", headers=headers_a)
        read_blocked = client.get("/api/v1/test/read", headers=headers_b)

    assert first.status_code == 200
    assert blocked.status_code == 429
    assert read_first.status_code == 200
    assert read_blocked.status_code == 429


def test_forwarded_for_is_not_trusted_by_default() -> None:
    with _client(_settings(rate_limit_auth_requests=1)) as client:
        first = client.get("/api/v1/auth/test", headers={"X-Forwarded-For": "198.51.100.1"})
        spoofed = client.get("/api/v1/auth/test", headers={"X-Forwarded-For": "198.51.100.2"})

    assert first.status_code == 200
    assert spoofed.status_code == 429


def test_forwarded_for_is_used_with_configured_trusted_proxy_hops() -> None:
    settings = _settings(rate_limit_auth_requests=1, rate_limit_trusted_proxy_hops=1)
    with _client(settings) as client:
        first = client.get("/api/v1/auth/test", headers={"X-Forwarded-For": "198.51.100.1"})
        second = client.get("/api/v1/auth/test", headers={"X-Forwarded-For": "198.51.100.2"})
        blocked = client.get("/api/v1/auth/test", headers={"X-Forwarded-For": "198.51.100.1"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert blocked.status_code == 429


def test_disabled_rate_limiting_allows_repeated_requests() -> None:
    with _client(_settings(rate_limit_enabled=False, rate_limit_auth_requests=1)) as client:
        for _ in range(5):
            assert client.get("/api/v1/auth/test").status_code == 200


class _FailingLimiter:
    async def check(self, key: str, *, limit: int, window_seconds: int):
        raise RuntimeError("limiter exploded")

    async def aclose(self) -> None:
        return None


def test_limiter_error_fails_open_with_warning(monkeypatch, caplog: logging.LogRecord) -> None:
    monkeypatch.setattr("app.main.build_rate_limiter", lambda settings: _FailingLimiter())
    settings = _settings(rate_limit_mutation_requests=1)
    with caplog.at_level(logging.WARNING), _client(settings) as client:
        first = client.post("/api/v1/test/mutation")
        second = client.post("/api/v1/test/mutation")

    assert first.status_code == 200
    assert second.status_code == 200
    assert any(
        "Rate limiter raised unexpectedly" in record.getMessage() for record in caplog.records
    )
