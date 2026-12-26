"""Configuration validation and secret-handling tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings

VALID_URL = "postgresql+psycopg://cifi:local-test-password@localhost:5432/cifi"


def test_plain_postgresql_url_is_normalised_to_psycopg() -> None:
    settings = Settings(_env_file=None, database_url="postgresql://u:p@localhost:5432/db")

    assert settings.sqlalchemy_url == "postgresql+psycopg://u:p@localhost:5432/db"


def test_password_is_masked_in_repr_and_str() -> None:
    settings = Settings(_env_file=None, database_url=VALID_URL)

    assert "local-test-password" not in repr(settings)
    assert "local-test-password" not in str(settings)


def test_non_postgres_url_is_rejected_without_echoing_the_value() -> None:
    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None, database_url="mysql://u:supersecret@localhost/db")

    message = str(excinfo.value)
    assert "supersecret" not in message
    assert "PostgreSQL" in message


def test_missing_database_url_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_debug_is_rejected_in_production() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            debug=True,
            database_url=VALID_URL,
        )


def test_pool_size_bounds_are_enforced() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, db_pool_size=0)


def test_production_requires_secret_key() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment="production", database_url=VALID_URL)

    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=VALID_URL,
        secret_key="x" * 32,
        orchestration_backend="celery",
        redis_url="redis://localhost:6379/0",
    )
    assert settings.session_cookie_secure_resolved is True


def test_github_app_id_requires_private_key() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, github_app_id=123)


def test_frontend_url_must_be_http() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, frontend_url="javascript:alert(1)")


def test_github_api_base_url_requires_https_or_loopback() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, github_api_base_url="http://evil.example")


def test_webhook_configured_reflects_secret() -> None:
    assert Settings(_env_file=None, database_url=VALID_URL).webhook_configured is False
    assert (
        Settings(
            _env_file=None, database_url=VALID_URL, github_webhook_secret=""
        ).webhook_configured
        is False
    )
    assert (
        Settings(
            _env_file=None, database_url=VALID_URL, github_webhook_secret="webhook-secret"
        ).webhook_configured
        is True
    )


def test_production_github_app_requires_webhook_secret() -> None:
    key = "-----BEGIN RSA PRIVATE KEY-----\nMIIB\n-----END RSA PRIVATE KEY-----"
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            database_url=VALID_URL,
            secret_key="x" * 32,
            github_app_id=123,
            github_app_private_key=key,
            orchestration_backend="celery",
            redis_url="redis://localhost:6379/0",
        )

    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=VALID_URL,
        secret_key="x" * 32,
        github_app_id=123,
        github_app_private_key=key,
        github_webhook_secret="webhook-secret",
        orchestration_backend="celery",
        redis_url="redis://localhost:6379/0",
    )
    assert settings.webhook_configured is True


# --- orchestration settings -------------------------------------------------


def test_redis_url_is_hidden_and_accepts_redis_schemes() -> None:
    settings = Settings(
        _env_file=None,
        database_url=VALID_URL,
        orchestration_backend="celery",
        redis_url=" rediss://:redis-local-secret@redis.internal:6380/1 ",
    )

    assert settings.redis_url_value == "rediss://:redis-local-secret@redis.internal:6380/1"
    assert "redis-local-secret" not in repr(settings)
    assert "redis-local-secret" not in str(settings)
    assert settings.celery_enabled is True


def test_invalid_redis_url_is_rejected_without_echoing_value() -> None:
    with pytest.raises(ValidationError) as excinfo:
        Settings(
            _env_file=None,
            database_url=VALID_URL,
            orchestration_backend="celery",
            redis_url="http://user:redis-local-secret@localhost:6379/0",
        )

    assert "redis-local-secret" not in str(excinfo.value)
    assert "REDIS_URL" in str(excinfo.value)


def test_redis_url_rejects_whitespace_and_invalid_port() -> None:
    for value in (
        "redis://localhost:6379/0 extra",
        "redis://localhost:not-a-port/0",
        "redis:///0",
    ):
        with pytest.raises(ValidationError):
            Settings(
                _env_file=None,
                database_url=VALID_URL,
                orchestration_backend="celery",
                redis_url=value,
            )


def test_celery_backend_requires_redis_url_unless_eager() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url=VALID_URL,
            orchestration_backend="celery",
            redis_url=None,
        )

    eager = Settings(
        _env_file=None,
        database_url=VALID_URL,
        orchestration_backend="celery",
        redis_url=None,
        celery_task_always_eager=True,
    )
    assert eager.celery_enabled is True
    assert eager.redis_url_value is None


def test_eager_celery_is_rejected_in_production() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            database_url=VALID_URL,
            secret_key="x" * 32,
            orchestration_backend="celery",
            redis_url="redis://localhost:6379/0",
            celery_task_always_eager=True,
        )


def test_production_requires_celery_and_redis() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            database_url=VALID_URL,
            secret_key="x" * 32,
            orchestration_backend="inline",
            redis_url=None,
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            database_url=VALID_URL,
            secret_key="x" * 32,
            orchestration_backend="celery",
            redis_url=None,
        )


@pytest.mark.parametrize(
    "queue", ["", "Upper", "has space", "slash/queue", "a" * 65, "-leading", "queue.name"]
)
def test_celery_queue_name_is_validated(queue: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, celery_task_queue=queue)


@pytest.mark.parametrize(
    "overrides",
    [
        {"investigation_max_attempts": 0},
        {"investigation_max_attempts": 11},
        {"investigation_retry_base_seconds": 10, "investigation_retry_max_seconds": 9},
        {
            "investigation_task_soft_time_limit_seconds": 120,
            "investigation_task_time_limit_seconds": 120,
        },
        {
            "investigation_task_time_limit_seconds": 180,
            "investigation_stale_timeout_seconds": 180,
        },
        {"investigation_recovery_interval_seconds": 10},
        {"log_purge_batch_size": 0},
        {"log_purge_max_batches": 0},
    ],
)
def test_orchestration_numeric_bounds_and_cross_field_checks(overrides: dict) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, **overrides)


def test_production_requires_rate_limiting_enabled() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            database_url=VALID_URL,
            secret_key="x" * 32,
            orchestration_backend="celery",
            redis_url="redis://localhost:6379/0",
            rate_limit_enabled=False,
        )


@pytest.mark.parametrize(
    "prefix", ["", "Upper", "has space", "slash/prefix", "a" * 65, "-leading", "a.b"]
)
def test_rate_limit_key_prefix_is_validated(prefix: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, rate_limit_key_prefix=prefix)


# --- observability settings -------------------------------------------------


def test_metrics_default_by_environment_and_production_requires_token_to_enable() -> None:
    assert Settings(_env_file=None, database_url=VALID_URL).metrics_enabled_resolved is True
    assert (
        Settings(
            _env_file=None, environment="test", database_url=VALID_URL
        ).metrics_enabled_resolved
        is True
    )
    production = Settings(
        _env_file=None,
        environment="production",
        database_url=VALID_URL,
        secret_key="x" * 32,
        orchestration_backend="celery",
        redis_url="redis://localhost:6379/0",
    )
    assert production.metrics_enabled_resolved is False

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            database_url=VALID_URL,
            secret_key="x" * 32,
            orchestration_backend="celery",
            redis_url="redis://localhost:6379/0",
            metrics_enabled=True,
        )

    enabled = Settings(
        _env_file=None,
        environment="production",
        database_url=VALID_URL,
        secret_key="x" * 32,
        orchestration_backend="celery",
        redis_url="redis://localhost:6379/0",
        metrics_enabled=True,
        metrics_bearer_token="metrics-token-1234567890",
    )
    assert enabled.metrics_enabled_resolved is True
    assert enabled.metrics_bearer_token_value == "metrics-token-1234567890"
    assert "metrics-token-1234567890" not in repr(enabled)
    assert "metrics-token-1234567890" not in str(enabled)


@pytest.mark.parametrize(
    "token", ["short", "has space with enough length", "token\ninjected-1234567", "a" * 257]
)
def test_metrics_bearer_token_is_validated_without_echoing_value(token: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None, database_url=VALID_URL, metrics_bearer_token=token)

    assert token not in str(exc_info.value)
