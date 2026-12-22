"""FastAPI dependency providers.

These are the only adapters between the web framework and the persistence /
configuration layers.
"""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import Settings


def get_app_settings(request: Request) -> Settings:
    """Return the settings bound to this application instance."""
    return request.app.state.settings


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield one session per request and always close it.

    No implicit commit: services decide transaction boundaries explicitly.
    """
    session_factory = request.app.state.session_factory
    session: Session = session_factory()
    try:
        yield session
    finally:
        session.close()
