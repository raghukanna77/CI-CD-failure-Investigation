"""Tests that keep the committed API documentation and OpenAPI snapshot honest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[3]
SNAPSHOT_PATH = REPO_ROOT / "docs" / "api" / "openapi.json"
DOCS_PATH = REPO_ROOT / "docs" / "api" / "README.md"
REDIRECT_PATHS = (
    "/api/v1/auth/github/login",
    "/api/v1/auth/github/callback",
    "/api/v1/github/install/callback",
)
EXPECTED_TAGS = {
    "auth",
    "organizations",
    "repositories",
    "github-app",
    "workflows",
    "investigations",
    "webhooks",
    "health",
}


def _schema() -> dict[str, Any]:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="postgresql+psycopg://docs:docs@localhost:5432/docs",
    )
    return create_app(settings).openapi()


def _operations(schema: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    operations: list[tuple[str, str, dict[str, Any]]] = []
    for path, methods in sorted(schema.get("paths", {}).items()):
        for method, operation in methods.items():
            if method.lower() in {"get", "post", "put", "patch", "delete"} and isinstance(
                operation, dict
            ):
                operations.append((method.upper(), path, operation))
    return operations


def test_committed_openapi_snapshot_matches_application() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    assert snapshot == _schema(), (
        "docs/api/openapi.json is stale; regenerate with "
        "`uv run python scripts/export_openapi.py ../docs/api/openapi.json`"
    )


def test_every_openapi_path_is_documented_in_reference() -> None:
    schema = _schema()
    docs = DOCS_PATH.read_text(encoding="utf-8")
    missing = [path for path in schema.get("paths", {}) if path not in docs]
    assert missing == []


def test_operations_have_unique_ids_summaries_and_known_tags() -> None:
    operations = _operations(_schema())
    assert operations
    operation_ids: list[str] = []
    for method, path, operation in operations:
        operation_id = operation.get("operationId")
        assert isinstance(operation_id, str) and operation_id, f"{method} {path}"
        operation_ids.append(operation_id)

        summary = operation.get("summary")
        assert isinstance(summary, str) and summary.strip(), f"{method} {path}"

        tags = operation.get("tags")
        assert isinstance(tags, list) and tags, f"{method} {path}"
        assert set(tags) <= EXPECTED_TAGS, f"{method} {path}: {tags}"

        responses = operation.get("responses", {})
        assert responses, f"{method} {path}"

    assert len(operation_ids) == len(set(operation_ids))


def test_redirect_endpoints_document_302() -> None:
    schema = _schema()
    for path in REDIRECT_PATHS:
        responses = schema["paths"][path]["get"]["responses"]
        assert "302" in responses, f"{path} must document its 302 redirect"
        assert "200" not in responses, f"{path} must not document a 200 JSON response"


def test_docs_reference_required_contract_topics() -> None:
    docs = DOCS_PATH.read_text(encoding="utf-8")
    for needle in (
        "X-CSRF-Token",
        "csrf_failed",
        "X-Hub-Signature-256",
        "openapi.json",
        "investigation/status",
        "Role hierarchy",
        "Error envelope",
        "rate_limited",
        "Retry-After",
        "/audit-logs",
    ):
        assert needle in docs, f"docs/api/README.md is missing {needle!r}"
