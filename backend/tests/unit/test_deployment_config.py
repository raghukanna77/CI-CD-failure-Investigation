"""Static invariants for Docker/deployment assets (Phase 17).

These tests do not start Docker; they guard the checked-in configuration
against regressions that would quietly weaken the production topology (root
containers, exposed datastores, missing hardening or a metrics endpoint leaking
through the public frontend). Runtime verification of the built images is
documented in ``docs/deployment/README.md``.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _read(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


def test_backend_image_is_locked_non_root_and_excludes_env_files() -> None:
    dockerfile = _read("backend/Dockerfile")
    assert "uv sync --frozen --no-dev --extra s3 --no-install-project" in dockerfile
    assert "USER 10001:10001" in dockerfile
    assert "COPY . ." not in dockerfile
    assert "COPY .env" not in dockerfile
    dockerignore = _read("backend/.dockerignore")
    assert ".env\n" in dockerignore
    assert "tests/" in dockerignore
    assert "--no-proxy-headers" in dockerfile
    assert "python -m pip uninstall --yes pip" in dockerfile
    assert "pip-*.dist-info" in dockerfile


def test_frontend_nginx_blocks_metrics_and_sets_restrictive_headers() -> None:
    nginx = _read("frontend/nginx.conf")
    assert "listen 8080;" in nginx
    assert "server_tokens off;" in nginx
    assert "location = /metrics" in nginx
    metrics_block = nginx.split("location = /metrics", 1)[1].split("}", 1)[0]
    assert "return 404;" in metrics_block
    assert "default-src 'self'" in nginx
    assert "frame-ancestors 'none'" in nginx
    assert "connect-src 'self'" in nginx
    assert 'X-Content-Type-Options "nosniff" always' in nginx
    assert 'X-Frame-Options "DENY" always' in nginx
    assert "client_max_body_size 1m;" in nginx
    dockerignore = _read("frontend/.dockerignore")
    assert ".env\n" in dockerignore
    assert "node_modules/" in dockerignore


def test_frontend_image_uses_unprivileged_nginx_and_locked_install() -> None:
    dockerfile = _read("frontend/Dockerfile")
    assert "RUN npm ci --no-audit --no-fund" in dockerfile
    assert (
        "FROM nginxinc/nginx-unprivileged:1.30.6-alpine@sha256:"
        "f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03 AS runtime" in dockerfile
    )
    assert "apk del --no-cache" in dockerfile
    assert "apk upgrade --no-cache" in dockerfile
    assert "EXPOSE 8080" in dockerfile
    assert "USER 101" in dockerfile


def test_all_application_and_service_base_images_are_digest_pinned() -> None:
    backend = _read("backend/Dockerfile")
    frontend = _read("frontend/Dockerfile")
    prod_compose = _read("docker-compose.prod.yml")
    local_compose = _read("docker-compose.yml")
    ci_workflow = _read(".github/workflows/ci.yml")

    for image in (
        "ghcr.io/astral-sh/uv:0.13.9",
        "python:3.13-slim-bookworm",
    ):
        assert f"{image}@sha256:" in backend
    for image in ("node:24-alpine", "nginxinc/nginx-unprivileged:1.30.6-alpine"):
        assert f"{image}@sha256:" in frontend
    for image in ("postgres:16-alpine", "redis:7-alpine"):
        assert f"{image}@sha256:" in prod_compose
        assert f"{image}@sha256:" in local_compose
        assert f"{image}@sha256:" in ci_workflow


def test_prod_compose_hardens_app_containers_and_keeps_datastores_internal() -> None:
    compose = _read("docker-compose.prod.yml")
    assert compose.count("<<: *hardening") == 5  # migrate, db-init, api, worker, beat
    hardening = compose.split("\nx-hardening: &hardening\n", 1)[1].split("\nservices:\n", 1)[0]
    assert "read_only: true" in hardening
    assert "cap_drop:\n    - ALL" in hardening
    assert "no-new-privileges:true" in hardening
    assert "privileged:" not in compose
    assert "/var/run/docker.sock" not in compose
    assert "5432:5432" not in compose
    assert "6379:6379" not in compose
    assert "127.0.0.1:${FRONTEND_PORT:-8080}:8080" in compose

    frontend_section = compose.split("\n  frontend:\n", 1)[1].split("\nvolumes:\n", 1)[0]
    assert "read_only: true" in frontend_section
    assert "cap_drop:" in frontend_section
    assert "no-new-privileges:true" in frontend_section

    services = compose.split("\n  postgres:\n", 1)[1]
    postgres_section = services.split("\n  redis:\n", 1)[0]
    assert "ports:" not in postgres_section
    assert "no-new-privileges:true" in postgres_section
    assert "read_only: true" in postgres_section
    assert "cap_drop:\n      - ALL" in postgres_section
    assert "- /var/run/postgresql" in postgres_section
    redis_section = compose.split("\n  redis:\n", 1)[1].split("\n  migrate:\n", 1)[0]
    assert "ports:" not in redis_section
    assert "no-new-privileges:true" in redis_section
    assert "read_only: true" in redis_section
    assert "cap_drop:\n      - ALL" in redis_section
    assert "postgres:16-alpine" in compose
    assert "redis:7-alpine" in compose


def test_prod_compose_uses_least_privilege_runtime_role_and_one_shot_migrations() -> None:
    compose = _read("docker-compose.prod.yml")
    assert "APP_DB_PASSWORD:?APP_DB_PASSWORD must be set" in compose
    assert "postgresql+psycopg://${APP_DB_USER:-cifi_app}:${APP_DB_PASSWORD" in compose
    assert 'command: ["alembic", "upgrade", "head"]' in compose
    assert "condition: service_completed_successfully" in compose
    assert "--host postgres" in compose
    assert "ENVIRONMENT: production" in compose
    assert 'RATE_LIMIT_ENABLED: "true"' in compose
    assert 'RATE_LIMIT_TRUSTED_PROXY_HOPS: "1"' in compose
    assert "env_file:\n      - ${APP_ENV_FILE:-.env.production}" in compose
    assert "${APP_ENV_FILE:-.env}\n" not in compose
    # The runtime services must not receive the owner/runtime DB passwords in
    # addition to their dedicated DATABASE_URL connection string.
    api_section = compose.split("\n  api:\n", 1)[1].split("\n  worker:\n", 1)[0]
    assert 'POSTGRES_PASSWORD: ""' in api_section
    assert 'APP_DB_PASSWORD: ""' in api_section
    assert 'REDIS_PASSWORD: ""' in api_section


def test_runtime_role_sql_is_dml_only_and_audit_append_only() -> None:
    sql = _read("infrastructure/postgres/init-runtime-role.sql")
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC;" in sql
    assert (
        'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"app_user";' in sql
    )
    assert (
        'REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLE public.alembic_version FROM :"app_user";'
        in sql
    )
    assert 'REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_logs FROM :"app_user";' in sql
    assert "GRANT ALL" not in sql
    assert "SUPERUSER" not in sql


def test_env_example_documents_production_runtime_role() -> None:
    env_example = _read(".env.example")
    assert "APP_DB_USER=cifi_app" in env_example
    assert "APP_DB_PASSWORD=replace-with-a-runtime-db-password" in env_example
    assert "docker-compose.prod.yml" in env_example


def test_deployment_docs_exist_and_label_planned_controls() -> None:
    readme = _read("docs/deployment/README.md")
    runbook = _read("docs/deployment/RUNBOOK.md")
    assert "**Planned**" in readme
    assert "TLS terminates at an external reverse proxy" in readme
    assert "pg_dump" in runbook
    assert "recover_stale_investigations" in runbook
    assert "METRICS_BEARER_TOKEN" in runbook
