"""Contract tests that keep secret-shaped fields out of the public API schema."""

from __future__ import annotations

from app.core.config import Settings
from app.main import create_app

SECRET_WORDS = (
    "token",
    "secret",
    "password",
    "private_key",
    "credential",
    "api_key",
)


def _schema() -> dict:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="postgresql+psycopg://u:p@localhost:5432/db",
    )
    return create_app(settings).openapi()


def test_no_response_schema_exposes_secret_fields() -> None:
    schema = _schema()
    offenders: list[tuple[str, str]] = []
    for name, component in schema.get("components", {}).get("schemas", {}).items():
        for field_name in component.get("properties", {}):
            lowered = field_name.lower()
            if any(word in lowered for word in SECRET_WORDS):
                offenders.append((name, field_name))
    assert offenders == []


def test_no_path_or_query_parameter_is_secret_shaped() -> None:
    schema = _schema()
    offenders: list[tuple[str, str]] = []
    for path, methods in schema.get("paths", {}).items():
        for method, operation in methods.items():
            if not isinstance(operation, dict):
                continue
            params = operation.get("parameters", [])
            body_schema = (
                operation.get("requestBody", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
            )
            properties = body_schema.get("properties", {}) if isinstance(body_schema, dict) else {}
            names = [param.get("name", "") for param in params if isinstance(param, dict)] + list(
                properties
            )
            for name in names:
                lowered = str(name).lower()
                if any(word in lowered for word in SECRET_WORDS):
                    offenders.append((f"{method.upper()} {path}", str(name)))
    assert offenders == []


def test_github_installation_response_schema_has_no_token() -> None:
    schema = _schema()
    installation = schema["components"]["schemas"]["GithubInstallationOut"]
    properties = set(installation["properties"])
    assert properties == {
        "id",
        "installation_id",
        "account_login",
        "account_type",
        "suspended_at",
        "created_at",
        "repositories",
    }
    repository = schema["components"]["schemas"]["RepositoryOut"]
    assert "installation_id" not in repository["properties"]
