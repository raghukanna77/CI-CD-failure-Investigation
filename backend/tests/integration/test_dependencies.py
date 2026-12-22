"""Dependency lifecycle tests.

The request-scoped session must be closed even when the handler raises;
otherwise a pool connection leaks under load.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.dependencies import get_db
from app.main import create_app


class ClosableSession:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class SessionFactory:
    def __init__(self) -> None:
        self.created: list[ClosableSession] = []

    def __call__(self) -> ClosableSession:
        session = ClosableSession()
        self.created.append(session)
        return session


def test_get_db_closes_the_session_when_the_handler_raises() -> None:
    app: FastAPI = create_app()
    factory = SessionFactory()

    @app.get("/_test/explode")
    def explode(db: Annotated[Session, Depends(get_db)]) -> None:  # pragma: no cover
        raise RuntimeError("handler failed")

    with TestClient(app, raise_server_exceptions=False) as client:
        # Replace the factory after startup so the lifespan-created engine is
        # not used for this request.
        app.state.session_factory = factory
        response = client.get("/_test/explode")

    assert response.status_code == 500
    assert len(factory.created) == 1
    assert factory.created[0].closed is True
