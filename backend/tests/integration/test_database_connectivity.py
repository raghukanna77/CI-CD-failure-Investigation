"""Opt-in test against a real PostgreSQL instance.

Run with:

    TEST_DATABASE_URL=postgresql+psycopg://cifi:<pw>@localhost:5432/cifi \
        uv run pytest -m integration_db

Skipped by default so the ordinary suite needs no infrastructure.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.db.session import create_db_engine

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration_db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured"),
]


def test_engine_connects_and_executes_select_one() -> None:
    settings = Settings(_env_file=None, database_url=TEST_DATABASE_URL)
    engine = create_db_engine(settings)

    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()


def test_alembic_version_table_exists() -> None:
    """Proves migrations were applied to this database, not just that it is up."""
    settings = Settings(_env_file=None, database_url=TEST_DATABASE_URL)
    engine = create_db_engine(settings)

    try:
        with engine.connect() as connection:
            exists = connection.execute(
                text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
            ).scalar_one()
    finally:
        engine.dispose()

    assert exists is True
