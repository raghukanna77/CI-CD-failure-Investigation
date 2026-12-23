"""HTTP hardening tests: headers, request ids, body limits, CORS, docs toggle."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

VALID_URL = "postgresql+psycopg://cifi:test-password@localhost:5432/cifi"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": VALID_URL,
        "environment": "test",
        "log_level": "INFO",
        "secret_key": "test-secret-key-for-settings-tests-only-32chars",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def _client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


@pytest.fixture
def echo_client() -> Iterator[TestClient]:
    settings = _settings(max_request_body_bytes=1024)
    app: FastAPI = create_app(settings)

    @app.post("/echo")
    async def echo(request: Request) -> dict[str, int]:
        body = await request.body()
        return {"size": len(body)}

    with TestClient(app) as client:
        yield client


def test_security_headers_are_present_on_health() -> None:
    with _client(_settings()) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in response.headers["permissions-policy"]
    assert (
        response.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    )
    assert "strict-transport-security" not in response.headers


def test_production_enables_hsts_and_disables_docs_by_default() -> None:
    settings = _settings(
        environment="production",
        orchestration_backend="celery",
        redis_url="redis://localhost:6379/0",
    )
    assert settings.docs_enabled_resolved is False

    with _client(settings) as client:
        health = client.get("/health")
        docs = client.get("/docs")
        openapi = client.get("/openapi.json")

    assert health.status_code == 200
    assert "max-age=" in health.headers["strict-transport-security"]
    assert docs.status_code == 404
    assert openapi.status_code == 404


def test_docs_are_available_in_development_and_excluded_from_csp() -> None:
    with _client(_settings()) as client:
        docs = client.get("/docs")
        health = client.get("/health")

    assert docs.status_code == 200
    assert "content-security-policy" not in docs.headers
    assert "content-security-policy" in health.headers


def test_docs_can_be_disabled_explicitly() -> None:
    with _client(_settings(docs_enabled=False)) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/health").status_code == 200


def test_valid_request_id_is_echoed() -> None:
    with _client(_settings()) as client:
        response = client.get("/health", headers={"X-Request-ID": "req-abc_123.4"})

    assert response.headers["x-request-id"] == "req-abc_123.4"


def test_missing_or_malformed_request_id_is_replaced() -> None:
    with _client(_settings()) as client:
        generated = client.get("/health").headers["x-request-id"]
        malformed = client.get("/health", headers={"X-Request-ID": "bad id\ninjected"}).headers[
            "x-request-id"
        ]

    assert len(generated) == 32
    assert malformed != "bad id\ninjected"
    assert len(malformed) == 32
    assert "\n" not in malformed


def test_404_response_also_carries_request_id_and_headers() -> None:
    with _client(_settings()) as client:
        response = client.get("/does-not-exist")

    assert response.status_code == 404
    assert response.headers["x-request-id"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_body_within_limit_is_accepted(echo_client: TestClient) -> None:
    response = echo_client.post("/echo", content=b"x" * 1024)

    assert response.status_code == 200
    assert response.json() == {"size": 1024}


def test_body_over_limit_is_rejected_with_413_envelope(echo_client: TestClient) -> None:
    response = echo_client.post("/echo", content=b"x" * 1025)

    assert response.status_code == 413
    assert response.json() == {
        "error": {"code": "payload_too_large", "message": "Request body is too large."}
    }
    assert response.headers["x-request-id"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_chunked_body_over_limit_is_rejected(echo_client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        yield b"x" * 600
        yield b"x" * 600

    response = echo_client.post("/echo", content=chunks())

    assert response.status_code == 413


def test_cors_is_denied_by_default() -> None:
    with _client(_settings()) as client:
        response = client.get("/health", headers={"Origin": "https://evil.example"})

    assert "access-control-allow-origin" not in response.headers


def test_cors_allows_configured_origin_only() -> None:
    settings = _settings(cors_allow_origins=["http://localhost:5173"])
    with _client(settings) as client:
        allowed = client.options(
            "/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        denied = client.get("/health", headers={"Origin": "https://evil.example"})

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in denied.headers


def test_wildcard_cors_origin_is_rejected_at_startup() -> None:
    with pytest.raises(Exception, match="explicit origins"):
        _settings(cors_allow_origins=["*"])


def test_non_http_cors_origin_is_rejected() -> None:
    with pytest.raises(Exception, match="http://"):
        _settings(cors_allow_origins=["localhost:5173"])
