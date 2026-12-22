"""Health service behaviour, isolated from HTTP and from a real database."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import OperationalError

from app.services.health import probe_database


class StubSession:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.statements: list[str] = []

    def execute(self, statement: object) -> None:
        self.statements.append(str(statement))
        if self.error is not None:
            raise self.error


def test_probe_reports_reachable_and_runs_select_one() -> None:
    session = StubSession()

    result = probe_database(session)  # type: ignore[arg-type]

    assert result.reachable is True
    assert any("SELECT 1" in statement for statement in session.statements)


def test_probe_reports_unreachable_on_sqlalchemy_error() -> None:
    error = OperationalError("SELECT 1", {}, ConnectionRefusedError("refused"))

    result = probe_database(StubSession(error=error))  # type: ignore[arg-type]

    assert result.reachable is False


def test_probe_does_not_swallow_programming_errors() -> None:
    """Only SQLAlchemyError means 'database down'; bugs must surface as 500s."""
    session = StubSession(error=RuntimeError("typo in the probe"))

    with pytest.raises(RuntimeError):
        probe_database(session)  # type: ignore[arg-type]
