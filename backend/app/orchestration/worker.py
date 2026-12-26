"""Worker-side dependency construction (database session factory + log storage)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import create_session_factory
from app.storage.logs import LogStorage, build_log_storage


@dataclass(frozen=True)
class WorkerContext:
    settings: Settings
    session_factory: sessionmaker[Session]
    storage: LogStorage


@lru_cache(maxsize=4)
def _cached_engine(
    url: str,
    pool_size: int,
    max_overflow: int,
    pool_timeout: int,
    echo: bool,
) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout,
        echo=echo,
    )


def build_worker_context(settings: Settings | None = None) -> WorkerContext:
    """Build a reusable worker context from the process environment.

    The engine is cached per worker process (keyed by connection settings) so
    every task does not open fresh pools. Tests inject their own context.
    """
    resolved = settings or get_settings()
    # Celery configures its own loggers; install the matching application
    # handler so ``app.*`` logs are structured JSON in production and include
    # the propagated request id. Idempotent in tests.
    configure_logging(resolved.log_level, json_output=resolved.is_production)
    engine = _cached_engine(
        resolved.sqlalchemy_url,
        resolved.db_pool_size,
        resolved.db_max_overflow,
        resolved.db_pool_timeout_seconds,
        resolved.db_echo,
    )
    return WorkerContext(
        settings=resolved,
        session_factory=create_session_factory(engine),
        storage=build_log_storage(resolved),
    )
