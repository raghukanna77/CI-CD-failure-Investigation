"""Centralised error-handling contract tests."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.main import create_app


class Payload(BaseModel):
    name: str


def test_unknown_route_returns_404_envelope(client: TestClient) -> None:
    response = client.get("/does-not-exist")

    assert response.status_code == 404
    assert response.json() == {"error": {"code": "not_found", "message": "Not Found"}}


def test_validation_error_returns_422_envelope_without_echoing_input() -> None:
    app: FastAPI = create_app()

    @app.post("/_test/validate")
    def validate(payload: Payload) -> Payload:  # pragma: no cover - route under test
        return payload

    with TestClient(app) as client:
        response = client.post("/_test/validate", json={"name": 123})

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]
    assert "123" not in str(body["error"]["details"])


def test_unhandled_exception_returns_generic_500() -> None:
    app: FastAPI = create_app()

    @app.get("/_test/boom")
    def boom() -> None:  # pragma: no cover - route under test
        raise RuntimeError("internal-detail-that-must-not-leak")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_test/boom")

    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": "An unexpected error occurred."}
    }
    assert "internal-detail" not in response.text
    assert "RuntimeError" not in response.text
