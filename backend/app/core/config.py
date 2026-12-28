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

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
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

    # Rate limiting. In production Redis (already required for Celery) backs
    # shared atomic counters; without REDIS_URL a bounded in-process limiter is
    # used for local/test runs. Keys are HMAC/SHA-256 digests of the bucket and
    # client identity, never raw tokens or IP addresses.
    rate_limit_enabled: bool = True
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    rate_limit_auth_requests: int = Field(default=30, ge=1, le=1_000_000)
    rate_limit_mutation_requests: int = Field(default=120, ge=1, le=1_000_000)
    rate_limit_read_requests: int = Field(default=600, ge=1, le=1_000_000)
    rate_limit_webhook_requests: int = Field(default=120, ge=1, le=1_000_000)
    # Number of reverse proxies trusted to append ``X-Forwarded-For``. 0 means
    # the header is ignored and the socket peer address is used.
    rate_limit_trusted_proxy_hops: int = Field(default=0, ge=0, le=10)
    rate_limit_key_prefix: str = "cifi:ratelimit"

    # Observability. Metrics are enabled in development/test by default and
    # disabled in production unless explicitly enabled with a bearer token.
    # ``None`` means "use the environment default" (see
    # ``metrics_enabled_resolved``).
    metrics_enabled: bool | None = None
    metrics_bearer_token: SecretStr | None = None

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
    # Used to encrypt stored GitHub user tokens at rest (Fernet/SHA-256 key).
    secret_key: SecretStr | None = None

    # GitHub App. The private key is never logged or returned by the API.
    github_app_id: int | None = None
    github_app_slug: str | None = None
    github_app_private_key: SecretStr | None = None
    github_app_private_key_path: Path | None = None
    github_api_base_url: str = "https://api.github.com"
    github_max_retries: int = Field(default=3, ge=0, le=6)
    github_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    github_token_refresh_margin_seconds: int = Field(default=300, ge=0, le=1800)
    github_install_state_cookie_name: str = "cifi_install_state"
    github_install_state_ttl_seconds: int = Field(default=600, ge=60, le=3600)

    # GitHub webhooks. The endpoint fails closed (503) when the secret is unset.
    github_webhook_secret: SecretStr | None = None
    webhook_max_body_bytes: int = Field(default=1_000_000, ge=1024, le=10_000_000)

    # Log storage. Raw logs never enter PostgreSQL; only metadata and a
    # server-generated storage key are stored there.
    log_storage_backend: Literal["local", "s3"] = "local"
    log_storage_local_root: Path = PROJECT_ROOT / "var" / "logs"
    log_max_bytes: int = Field(default=20_000_000, ge=1024, le=200_000_000)
    log_max_lines: int = Field(default=200_000, ge=100, le=2_000_000)
    log_parse_max_line_chars: int = Field(default=16_384, ge=256, le=100_000)
    log_response_max_bytes: int = Field(default=1_000_000, ge=1024, le=20_000_000)
    log_retention_days: int = Field(default=30, ge=1, le=3650)
    log_fetch_max_jobs_per_run: int = Field(default=10, ge=1, le=100)
    log_sync_max_runs: int = Field(default=20, ge=1, le=100)

    # S3-compatible object storage (AWS S3, MinIO, Cloudflare R2, ...).
    log_s3_bucket: str | None = None
    log_s3_prefix: str = "logs"
    log_s3_region: str | None = None
    log_s3_endpoint_url: str | None = None
    log_s3_access_key_id: str | None = None
    log_s3_secret_access_key: SecretStr | None = None
    log_s3_use_ssl: bool = True
    log_s3_server_side_encryption: bool = True

    # Background orchestration (Celery + Redis). Redis is only the broker:
    # PostgreSQL remains the source of truth for investigation job state.
    orchestration_backend: Literal["inline", "celery"] = "inline"
    redis_url: SecretStr | None = None
    celery_task_queue: str = "investigations"
    celery_task_always_eager: bool = False
    investigation_max_attempts: int = Field(default=3, ge=1, le=10)
    investigation_retry_base_seconds: int = Field(default=15, ge=1, le=3600)
    investigation_retry_max_seconds: int = Field(default=300, ge=1, le=86_400)
    investigation_task_soft_time_limit_seconds: int = Field(default=120, ge=10, le=3600)
    investigation_task_time_limit_seconds: int = Field(default=180, ge=20, le=7200)
    investigation_requeue_after_seconds: int = Field(default=600, ge=30, le=86_400)
    investigation_stale_timeout_seconds: int = Field(default=900, ge=60, le=86_400)
    investigation_recovery_interval_seconds: int = Field(default=120, ge=30, le=3600)
    log_purge_interval_minutes: int = Field(default=60, ge=5, le=1440)
    log_purge_batch_size: int = Field(default=100, ge=1, le=1000)
    log_purge_max_batches: int = Field(default=10, ge=1, le=100)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def metrics_enabled_resolved(self) -> bool:
        if self.metrics_enabled is not None:
            return self.metrics_enabled
        return not self.is_production

    @property
    def metrics_bearer_token_value(self) -> str | None:
        if self.metrics_bearer_token is None:
            return None
        value = self.metrics_bearer_token.get_secret_value().strip()
        return value or None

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
    def secret_key_value(self) -> str:
        """Return the encryption key; raises if it was not configured.

        Validation guarantees it is present whenever OAuth or production is
        active, so callers can rely on it.
        """
        if self.secret_key is None or not self.secret_key.get_secret_value():
            raise RuntimeError("SECRET_KEY is not configured")
        return self.secret_key.get_secret_value()

    @property
    def github_app_configured(self) -> bool:
        return self.github_app_id is not None and self.github_private_key_pem is not None

    @property
    def webhook_configured(self) -> bool:
        return bool(self.github_webhook_secret and self.github_webhook_secret.get_secret_value())

    @property
    def redis_url_value(self) -> str | None:
        if self.redis_url is None:
            return None
        value = self.redis_url.get_secret_value().strip()
        return value or None

    @property
    def celery_enabled(self) -> bool:
        return self.orchestration_backend == "celery"

    @property
    def github_private_key_pem(self) -> str | None:
        """Resolve the PEM from the inline secret or a key file."""
        if self.github_app_private_key is not None:
            value = self.github_app_private_key.get_secret_value().strip()
            if value:
                return value
        if self.github_app_private_key_path is not None:
            path = self.github_app_private_key_path
            try:
                is_file = path.is_file()
            except OSError:
                raise ValueError(
                    "GitHub App private key file is not accessible when GITHUB_APP_ID is set"
                ) from None
            if is_file:
                try:
                    value = path.read_text(encoding="utf-8").strip()
                except (OSError, UnicodeDecodeError):
                    raise ValueError(
                        "GitHub App private key file is not readable or is not valid UTF-8 "
                        "when GITHUB_APP_ID is set"
                    ) from None
                # An empty/whitespace file (e.g. a non-secret placeholder used
                # when the GitHub App is disabled) must not satisfy validation.
                return value or None
        return None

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

        needs_secret_key = self.is_production or self.oauth_configured
        if needs_secret_key:
            key = self.secret_key.get_secret_value() if self.secret_key else ""
            if len(key) < 32:
                raise ValueError(
                    "SECRET_KEY must be set to at least 32 characters when "
                    "ENVIRONMENT=production or GitHub OAuth is configured"
                )
        if self.github_app_id is not None:
            pem = self.github_private_key_pem
            if pem is None:
                raise ValueError(
                    "GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH must provide "
                    "a non-empty readable PEM private key when GITHUB_APP_ID is set"
                )
            try:
                private_key = serialization.load_pem_private_key(pem.encode("utf-8"), password=None)
            except (ValueError, TypeError, UnsupportedAlgorithm, UnicodeEncodeError):
                raise ValueError(
                    "GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH must contain "
                    "a valid PEM-encoded RSA private key when GITHUB_APP_ID is set"
                ) from None
            if not isinstance(private_key, rsa.RSAPrivateKey):
                raise ValueError(
                    "GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH must contain "
                    "a valid PEM-encoded RSA private key when GITHUB_APP_ID is set"
                )
        if not self.github_api_base_url.startswith(
            ("https://", "http://127.0.0.1", "http://localhost")
        ):
            raise ValueError("GITHUB_API_BASE_URL must use HTTPS (or loopback for tests)")
        if self.is_production and self.github_app_configured and not self.webhook_configured:
            raise ValueError(
                "GITHUB_WEBHOOK_SECRET is required when the GitHub App is configured in production"
            )
        if self.log_storage_backend == "s3":
            if not self.log_s3_bucket:
                raise ValueError("LOG_S3_BUCKET is required when LOG_STORAGE_BACKEND=s3")
            if self.log_s3_endpoint_url and not self.log_s3_endpoint_url.startswith(
                ("https://", "http://127.0.0.1", "http://localhost")
            ):
                raise ValueError(
                    "LOG_S3_ENDPOINT_URL must use HTTPS (or loopback for local object storage)"
                )
        if bool(self.log_s3_access_key_id) != bool(self.log_s3_secret_access_key):
            raise ValueError(
                "LOG_S3_ACCESS_KEY_ID and LOG_S3_SECRET_ACCESS_KEY must be set together"
            )
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", self.celery_task_queue):
            raise ValueError("CELERY_TASK_QUEUE must match [a-z0-9][a-z0-9_-]{0,63}")
        if self.investigation_retry_base_seconds > self.investigation_retry_max_seconds:
            raise ValueError(
                "INVESTIGATION_RETRY_BASE_SECONDS must not exceed INVESTIGATION_RETRY_MAX_SECONDS"
            )
        if self.investigation_task_soft_time_limit_seconds >= (
            self.investigation_task_time_limit_seconds
        ):
            raise ValueError(
                "INVESTIGATION_TASK_SOFT_TIME_LIMIT_SECONDS must be less than "
                "INVESTIGATION_TASK_TIME_LIMIT_SECONDS"
            )
        if self.investigation_stale_timeout_seconds <= self.investigation_task_time_limit_seconds:
            raise ValueError(
                "INVESTIGATION_STALE_TIMEOUT_SECONDS must exceed "
                "INVESTIGATION_TASK_TIME_LIMIT_SECONDS"
            )
        redis_url = self.redis_url_value
        if redis_url is not None:
            contains_unsafe = any(
                ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in redis_url
            )
            parsed_redis = urlsplit(redis_url)
            try:
                _ = parsed_redis.port
            except ValueError:
                contains_unsafe = True
            if (
                contains_unsafe
                or parsed_redis.scheme not in ("redis", "rediss")
                or not parsed_redis.hostname
            ):
                raise ValueError(
                    "REDIS_URL must be a redis:// or rediss:// URL with a host (value hidden)"
                )
        if self.celery_task_always_eager and self.is_production:
            raise ValueError("CELERY_TASK_ALWAYS_EAGER must be false when ENVIRONMENT=production")
        if self.is_production and not self.celery_enabled:
            raise ValueError("ORCHESTRATION_BACKEND must be 'celery' when ENVIRONMENT=production")
        if self.celery_enabled and not self.celery_task_always_eager and redis_url is None:
            raise ValueError(
                "REDIS_URL is required when ORCHESTRATION_BACKEND=celery "
                "(unless CELERY_TASK_ALWAYS_EAGER is enabled for tests)"
            )
        if not re.fullmatch(r"[a-z0-9][a-z0-9:_-]{0,63}", self.rate_limit_key_prefix):
            raise ValueError("RATE_LIMIT_KEY_PREFIX must match [a-z0-9][a-z0-9:_-]{0,63}")
        if self.is_production and not self.rate_limit_enabled:
            raise ValueError("RATE_LIMIT_ENABLED must be true when ENVIRONMENT=production")
        metrics_token = self.metrics_bearer_token_value
        if metrics_token is not None and not re.fullmatch(
            r"[A-Za-z0-9._~+/=-]{16,256}", metrics_token
        ):
            raise ValueError(
                "METRICS_BEARER_TOKEN must be 16-256 characters of "
                "[A-Za-z0-9._~+/=-] (value hidden)"
            )
        if self.is_production and self.metrics_enabled is True and metrics_token is None:
            raise ValueError(
                "METRICS_BEARER_TOKEN is required when METRICS_ENABLED=true in production"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance (created once)."""
    # database_url is required but supplied by the environment, which mypy
    # cannot see; validation happens at runtime with a clear error message.
    return Settings()  # type: ignore[call-arg]
