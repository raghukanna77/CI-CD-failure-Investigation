"""HTTP-level tests for liveness and readiness.

The database dependency is overridden, so these tests are fast and do not
require PostgreSQL. A separate, opt-in test exercises a real server.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.dependencies import get_db


class HealthySession:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: object) -> None:
        self.statements.append(str(statement))


class UnreachableSession:
    def execute(self, statement: object) -> None:
        raise OperationalError(
            "SELECT 1",
            {},
            ConnectionRefusedError("password=hunter2 host=internal-db"),
        )


def test_liveness_returns_ok_without_touching_the_database(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "CI Failure Investigator"
    assert body["environment"] == "test"
    # The probe must never expose infrastructure details.
    assert "database" not in response.text.lower()
    assert "password" not in response.text.lower()


def test_readiness_returns_ok_when_database_answers(app: FastAPI) -> None:
    session = HealthySession()
    app.dependency_overrides[get_db] = lambda: session

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok"}}
    assert any("SELECT 1" in statement for statement in session.statements)


def test_readiness_returns_503_without_leaking_details(app: FastAPI) -> None:
    app.dependency_overrides[get_db] = lambda: UnreachableSession()

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    assert "hunter2" not in response.text
    assert "internal-db" not in response.text
    assert "SELECT 1" not in response.text


def test_openapi_documents_health_endpoints(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    assert "/health" in schema["paths"]
    assert "/health/ready" in schema["paths"]


def test_dependency_overrides_are_isolated_per_app() -> None:
    """Sanity check that overrides do not leak between application instances."""
    from app.main import create_app

    first = create_app()
    second = create_app()
    first.dependency_overrides[get_db] = lambda: HealthySession()

    assert first.dependency_overrides
    assert not second.dependency_overrides
