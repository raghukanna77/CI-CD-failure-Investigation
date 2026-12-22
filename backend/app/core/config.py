"""Centralised, environment-based application configuration.

Design notes
------------
* ``database_url`` is a :class:`~pydantic.SecretStr`, so ``repr()``/``str()`` of
  the settings object (and therefore most accidental log lines) never reveal
  the password.
* ``hide_input_in_errors`` stops Pydantic from echoing the offending input in
  validation errors. Without it, a bad ``DATABASE_URL`` would be printed in
  full - a real credential leak through logs.
* The settings object is created once and cached. Tests call
  ``get_settings.cache_clear()`` when they need a fresh read.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent

# Local overrides in backend/.env win over the shared project-root .env.
ENV_FILES = (PROJECT_ROOT / ".env", BACKEND_DIR / ".env")

Environment = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    """Validated runtime configuration.

    Every field can be supplied as an environment variable using its upper-case
    name (``DATABASE_URL``, ``LOG_LEVEL``, ...).
    """

    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    app_name: str = "CI Failure Investigator"
    app_version: str = "0.1.0"
    environment: Environment = "development"
    debug: bool = False
    log_level: LogLevel = "INFO"
    api_v1_prefix: str = "/api/v1"

    database_url: SecretStr
    db_echo: bool = False
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_pool_timeout_seconds: int = Field(default=30, ge=1, le=300)

    # HTTP hardening.
    docs_enabled: bool | None = None
    cors_allow_origins: list[str] = Field(default_factory=list)
    max_request_body_bytes: int = Field(default=1_000_000, ge=1024, le=50_000_000)

    # Authentication (GitHub OAuth). Secrets are optional so local tests and
    # health-only deployments work; endpoints report 503 when unconfigured.
    github_oauth_client_id: str | None = None
    github_oauth_client_secret: SecretStr | None = None
    github_oauth_redirect_uri: str = "http://localhost:8000/api/v1/auth/github/callback"
    frontend_url: str = "http://localhost:5173"

    session_cookie_name: str = "cifi_session"
    session_ttl_seconds: int = Field(default=28_800, ge=300, le=2_592_000)
    session_cookie_secure: bool | None = None
    oauth_state_cookie_name: str = "cifi_oauth_state"
    oauth_state_ttl_seconds: int = Field(default=600, ge=60, le=3600)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def docs_enabled_resolved(self) -> bool:
        """Docs are on in development/test, off in production unless overridden."""
        if self.docs_enabled is not None:
            return self.docs_enabled
        return not self.is_production

    @property
    def hsts_enabled(self) -> bool:
        return self.is_production

    @property
    def oauth_configured(self) -> bool:
        return bool(self.github_oauth_client_id and self.github_oauth_client_secret)

    @property
    def session_cookie_secure_resolved(self) -> bool:
        if self.session_cookie_secure is not None:
            return self.session_cookie_secure
        return self.is_production

    @property
    def sqlalchemy_url(self) -> str:
        """Return a driver-qualified URL for SQLAlchemy.

        Accepting plain ``postgresql://`` is a convenience for copy-pasted
        provider URLs; we always run through psycopg 3.
        """
        url = self.database_url.get_secret_value()
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url.removeprefix("postgresql://")
        return url

    @model_validator(mode="after")
    def _validate_runtime_rules(self) -> Settings:
        url = self.database_url.get_secret_value()
        if not url.startswith(("postgresql+psycopg://", "postgresql://")):
            # Deliberately no value in the message: a malformed URL can still
            # contain a password.
            raise ValueError(
                "DATABASE_URL must be a PostgreSQL URL "
                "(expected postgresql+psycopg://user:password@host:port/database)"
            )
        if self.is_production and self.debug:
            raise ValueError("DEBUG must be false when ENVIRONMENT=production")
        if "*" in self.cors_allow_origins:
            raise ValueError("CORS_ALLOW_ORIGINS must list explicit origins, not '*'")
        for origin in self.cors_allow_origins:
            if not origin.startswith(("http://", "https://")):
                raise ValueError("CORS_ALLOW_ORIGINS entries must start with http:// or https://")
        if bool(self.github_oauth_client_id) != bool(self.github_oauth_client_secret):
            raise ValueError(
                "GITHUB_OAUTH_CLIENT_ID and GITHUB_OAUTH_CLIENT_SECRET must be set together"
            )
        if self.github_oauth_redirect_uri and not self.github_oauth_redirect_uri.startswith(
            ("http://", "https://")
        ):
            raise ValueError("GITHUB_OAUTH_REDIRECT_URI must start with http:// or https://")
        if not self.frontend_url.startswith(("http://", "https://")):
            raise ValueError("FRONTEND_URL must start with http:// or https://")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance (created once)."""
    # database_url is required but supplied by the environment, which mypy
    # cannot see; validation happens at runtime with a clear error message.
    return Settings()  # type: ignore[call-arg]
