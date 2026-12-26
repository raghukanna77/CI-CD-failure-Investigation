"""HTTP-level tests for observability: access logs, metrics and /metrics access."""

from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.dependencies import get_db
from app.core.metrics import METRICS, PROMETHEUS_CONTENT_TYPE
from app.main import create_app

VALID_URL = "postgresql+psycopg://cifi:test-password@localhost:5432/cifi"
SECRET_KEY = "test-secret-key-for-settings-tests-only-32chars"


@pytest.fixture(autouse=True)
def _reset_metrics() -> None:
    METRICS.reset()
    yield
    METRICS.reset()


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": VALID_URL,
        "environment": "test",
        "log_level": "INFO",
        "secret_key": SECRET_KEY,
        "redis_url": None,
        "rate_limit_enabled": False,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def _client(settings: Settings, configure=None) -> TestClient:
    app = create_app(settings)
    if configure is not None:
        configure(app)
    return TestClient(app)


def test_metrics_endpoint_is_disabled_when_configured_off() -> None:
    settings = _settings(metrics_enabled=False)
    with _client(settings) as client:
        response = client.get("/metrics")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_metrics_endpoint_requires_configured_bearer_token() -> None:
    token = "metrics-token-" + "a" * 24
    settings = _settings(metrics_enabled=True, metrics_bearer_token=token)
    with _client(settings) as client:
        missing = client.get("/metrics")
        wrong = client.get("/metrics", headers={"Authorization": "Bearer wrong-token"})
        wrong_scheme = client.get("/metrics", headers={"Authorization": f"Basic {token}"})
        allowed = client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
        lowercase_scheme = client.get("/metrics", headers={"Authorization": f"bearer {token}"})

    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "unauthenticated"
    assert missing.headers["www-authenticate"] == "Bearer"
    assert wrong.status_code == 401
    assert wrong_scheme.status_code == 401
    assert allowed.status_code == 200
    assert lowercase_scheme.status_code == 200
    assert token not in allowed.text
    assert allowed.headers["content-type"] == PROMETHEUS_CONTENT_TYPE
    assert allowed.headers["cache-control"] == "no-store"
    assert allowed.headers["x-content-type-options"] == "nosniff"
    assert allowed.headers["x-request-id"]


def test_production_disables_metrics_by_default_and_allows_with_token() -> None:
    base = {
        "environment": "production",
        "orchestration_backend": "celery",
        "redis_url": "redis://localhost:6379/0",
        "secret_key": SECRET_KEY,
        "rate_limit_enabled": True,
    }
    disabled = _settings(**base)
    assert disabled.metrics_enabled_resolved is False
    with _client(disabled) as client:
        assert client.get("/metrics").status_code == 404

    token = "production-metrics-token-1234"
    enabled = _settings(**base, metrics_enabled=True, metrics_bearer_token=token)
    with _client(enabled) as client:
        denied = client.get("/metrics")
        allowed = client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
    assert denied.status_code == 401
    assert allowed.status_code == 200
    assert "strict-transport-security" in allowed.headers


def test_http_request_metrics_and_access_log_use_route_templates(caplog) -> None:
    settings = _settings(metrics_enabled=True)

    def configure(app: FastAPI) -> None:
        @app.get("/api/v1/observability-probe/{item_id}")
        def probe(item_id: str) -> dict[str, str]:
            return {"id": item_id}

    with (
        caplog.at_level(logging.INFO),
        _client(settings, configure) as client,
    ):
        response = client.get("/api/v1/observability-probe/secret-item-id?token=not-logged")

    assert response.status_code == 200

    access_records = [
        record
        for record in caplog.records
        if getattr(record, "event", None) == "http.request.completed"
    ]
    assert len(access_records) == 1
    record = access_records[0]
    assert record.method == "GET"  # type: ignore[attr-defined]
    assert record.route == "/api/v1/observability-probe/{item_id}"  # type: ignore[attr-defined]
    assert record.status == 200  # type: ignore[attr-defined]
    assert isinstance(record.duration_ms, float)  # type: ignore[attr-defined]
    app_log_text = "\n".join(
        record.getMessage() for record in caplog.records if record.name.startswith("app.")
    )
    assert "secret-item-id" not in app_log_text
    assert "not-logged" not in app_log_text

    with _client(settings, configure) as client:
        metrics = client.get("/metrics").text
    assert (
        'cifi_http_requests_total{method="GET",'
        'route="/api/v1/observability-probe/{item_id}",status="200"} 1'
    ) in metrics
    assert "secret-item-id" not in metrics
    assert "not-logged" not in metrics


def test_unmatched_paths_use_bounded_metric_label_and_do_not_leak_path() -> None:
    settings = _settings(metrics_enabled=True)
    with _client(settings) as client:
        response = client.get("/api/v1/private-secret-path-xyz")
        metrics = client.get("/metrics").text

    assert response.status_code == 404
    assert 'cifi_http_requests_total{method="GET",route="unmatched",status="404"} 1' in metrics
    assert "private-secret-path-xyz" not in metrics


def test_health_and_metrics_scrapes_are_excluded_from_http_metrics() -> None:
    settings = _settings(metrics_enabled=True)
    with _client(settings) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/metrics").status_code == 200
        metrics = client.get("/metrics").text

    assert "cifi_http_requests_total" not in metrics
    assert 'route="/health"' not in metrics
    assert 'route="/metrics"' not in metrics


def test_rate_limit_rejections_are_counted_by_bucket() -> None:
    settings = _settings(
        metrics_enabled=True,
        rate_limit_enabled=True,
        rate_limit_read_requests=1,
    )

    def configure(app: FastAPI) -> None:
        @app.get("/api/v1/observability-limited")
        def limited() -> dict[str, bool]:
            return {"ok": True}

    with _client(settings, configure) as client:
        first = client.get("/api/v1/observability-limited")
        blocked = client.get("/api/v1/observability-limited")
        metrics = client.get("/metrics").text

    assert first.status_code == 200
    assert blocked.status_code == 429
    assert 'cifi_rate_limit_rejections_total{bucket="read"} 1' in metrics
    assert (
        'cifi_http_requests_total{method="GET",route="/api/v1/observability-limited",'
        'status="200"} 1'
    ) in metrics
    # Rejected before routing, so the route template is not known yet.
    assert ('cifi_http_requests_total{method="GET",route="unmatched",status="429"} 1') in metrics


class _HealthySession:
    def execute(self, statement: object) -> None:
        return None


class _UnreachableSession:
    def execute(self, statement: object) -> None:
        raise OperationalError("SELECT 1", {}, ConnectionRefusedError("refused"))


def test_readiness_probe_outcomes_are_counted() -> None:
    settings = _settings(metrics_enabled=True)
    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: _HealthySession()
    with TestClient(app) as client:
        assert client.get("/health/ready").status_code == 200
        app.dependency_overrides[get_db] = lambda: _UnreachableSession()
        assert client.get("/health/ready").status_code == 503
        metrics = client.get("/metrics").text

    assert 'cifi_readiness_checks_total{check="database",result="ok"} 1' in metrics
    assert 'cifi_readiness_checks_total{check="database",result="unavailable"} 1' in metrics
