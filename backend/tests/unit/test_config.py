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
        )

    settings = Settings(
        _env_file=None,
        environment="production",
        database_url=VALID_URL,
        secret_key="x" * 32,
        github_app_id=123,
        github_app_private_key=key,
        github_webhook_secret="webhook-secret",
    )
    assert settings.webhook_configured is True
