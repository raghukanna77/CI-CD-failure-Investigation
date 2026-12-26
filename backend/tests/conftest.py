"""Shared test configuration.

Environment variables are set *before* any ``app`` import so the cached
``Settings`` instance used by the app is deterministic. Tests never talk to a
real database unless they opt in via ``TEST_DATABASE_URL``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

os.environ["ENVIRONMENT"] = "test"
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test_user:test_password@127.0.0.1:5432/test_db",
)

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.core.dependencies import get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.fakes import FakeGitHubAppClient, FakeGitHubOAuthClient  # noqa: E402

TEST_PASSWORD = "test-password"


def _generate_test_private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return pem.decode("ascii")


TEST_GITHUB_APP_PRIVATE_KEY = _generate_test_private_key()


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _test_database_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not configured")
    return url


@pytest.fixture
def db_session() -> Iterator[Session]:
    """Session bound to a transaction that is always rolled back.

    Every model test runs against the real PostgreSQL schema (constraints,
    cascades, enum checks) without leaving rows behind.
    """
    engine = create_engine(_test_database_url())
    connection = engine.connect()
    transaction = connection.begin()
    factory = sessionmaker(bind=connection, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
        engine.dispose()


@pytest.fixture
def db_factory() -> Iterator[sessionmaker[Session]]:
    """Session factory against the test DB; truncates every table afterwards.

    Unlike ``db_session``, services here really commit, which is what API tests
    need. Cleanup runs regardless of test outcome.
    """
    engine = create_engine(_test_database_url())
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        from app.db.base import Base

        table_names = ", ".join(f'"{name}"' for name in Base.metadata.tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))
        engine.dispose()


@pytest.fixture
def api_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=f"postgresql+psycopg://cifi:{TEST_PASSWORD}@127.0.0.1:5432/cifi_test",
        github_oauth_client_id="test-client-id",
        github_oauth_client_secret="test-client-secret",
        github_oauth_redirect_uri="http://testserver/api/v1/auth/github/callback",
        frontend_url="http://localhost:5173",
        secret_key="test-secret-key-for-encryption-only-not-production",
        github_app_id=123456,
        github_app_slug="ci-failure-investigator",
        github_app_private_key=TEST_GITHUB_APP_PRIVATE_KEY,
        github_api_base_url="https://api.github.com",
        github_webhook_secret="test-webhook-secret",
        log_storage_local_root=tmp_path / "logs",
        log_level="INFO",
        # Dedicated rate-limit tests enable limits explicitly; the broad API
        # integration suite makes many requests per test fixture.
        rate_limit_enabled=False,
    )


@pytest.fixture
def github_client() -> FakeGitHubOAuthClient:
    return FakeGitHubOAuthClient()


@pytest.fixture
def github_app_client() -> FakeGitHubAppClient:
    return FakeGitHubAppClient()


@pytest.fixture
def api_app(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    github_client: FakeGitHubOAuthClient,
    github_app_client: FakeGitHubAppClient,
) -> FastAPI:
    from app.api.deps import get_github_app_client, get_github_oauth_client

    app = create_app(api_settings)

    def override_get_db() -> Iterator[Session]:
        session = db_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_github_oauth_client] = lambda: github_client
    app.dependency_overrides[get_github_app_client] = lambda: github_app_client
    return app


@pytest.fixture
def api_client(api_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(api_app) as test_client:
        yield test_client
