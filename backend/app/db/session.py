"""Database engine and session factory.

This module is deliberately free of FastAPI imports. It exposes two small
factory functions; ``app.main`` owns the lifecycle (create on startup, dispose
on shutdown) and ``app.core.dependencies`` adapts the factory to a request
dependency.

``create_engine`` does not open a connection. The pool connects lazily on first
use, which is why the API can start while PostgreSQL is briefly unavailable.
"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings


def create_db_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.sqlalchemy_url,
        pool_pre_ping=True,  # cheap liveness check; avoids "server closed the connection"
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        echo=settings.db_echo,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(
        bind=engine,
        autoflush=False,  # flush explicitly; implicit flushes make bugs hard to reproduce
        expire_on_commit=False,  # let callers read attributes after commit
    )
