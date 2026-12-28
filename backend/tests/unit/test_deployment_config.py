"""Static invariants for Docker/deployment assets (Phase 17).

These tests do not start Docker; they guard the checked-in configuration
against regressions that would quietly weaken the production topology (root
containers, exposed datastores, missing hardening or a metrics endpoint leaking
through the public frontend). Runtime verification of the built images is
documented in ``docs/deployment/README.md``.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _read(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


def _compose_service_sections(compose: str) -> dict[str, str]:
    """Split ``docker-compose.prod.yml`` into two-space-indented service blocks."""
    matches = list(re.finditer(r"(?m)^  ([a-z][a-z0-9-]*):\n", compose))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(compose)
        section = compose[match.start() : end]
        top_level = re.search(r"(?m)^[a-z][a-z0-9-]*:\n", section[len(match.group(0)) :])
        if top_level:
            section = section[: len(match.group(0)) + top_level.start()]
        sections[match.group(1)] = section
    return sections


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
    assert 'RATE_LIMIT_TRUSTED_PROXY_HOPS: "2"' in compose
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


def test_prod_compose_mounts_github_app_pem_secret_read_only() -> None:
    compose = _read("docker-compose.prod.yml")
    assert "secrets:\n  github_app_private_key:\n" in compose
    assert "file: ${GITHUB_APP_PRIVATE_KEY_FILE:-/etc/cifi/github_app.pem}" in compose
    assert "/etc/cifi/github_app.pem" in compose
    assert "GITHUB_APP_PRIVATE_KEY_PATH: /run/secrets/github_app.pem" in compose
    # File-backed Compose secrets are read-only bind mounts; Compose ignores
    # uid/gid/mode for them, so declarations must not advertise those fields.
    assert "mode:" not in compose
    assert "uid:" not in compose
    assert "gid:" not in compose
    assert "0444" not in compose
    assert "Compose ignores" in compose
    assert "10001:10001" in compose
    assert "mode 0400" in compose

    sections = _compose_service_sections(compose)
    mount_block = (
        "secrets:\n"
        "      - source: github_app_private_key\n"
        "        target: /run/secrets/github_app.pem\n"
    )
    for service in ("migrate", "api", "worker", "beat"):
        assert mount_block in sections[service], f"{service} is missing the PEM secret mount"
        secret_block = sections[service].split("secrets:\n", 1)[1]
        assert "mode:" not in secret_block
        assert "uid:" not in secret_block
        assert "gid:" not in secret_block
    for service in ("postgres", "redis", "db-init", "frontend"):
        assert "github_app_private_key" not in sections[service]
        assert "secrets:" not in sections[service]


def test_prod_compose_backend_services_share_verified_non_root_runtime_identity() -> None:
    dockerfile = _read("backend/Dockerfile")
    assert "groupadd --gid 10001 cifi" in dockerfile
    assert "useradd --uid 10001 --gid 10001" in dockerfile
    assert "USER 10001:10001" in dockerfile

    compose = _read("docker-compose.prod.yml")
    service_block = compose.split("\nservices:\n", 1)[1].split("\nvolumes:\n", 1)[0]
    sections = _compose_service_sections(service_block)
    assert set(sections) == {
        "postgres",
        "redis",
        "migrate",
        "db-init",
        "api",
        "worker",
        "beat",
        "frontend",
    }
    for service in ("migrate", "api", "worker", "beat"):
        section = sections[service]
        assert "user:" not in section
        assert "entrypoint:" not in section
        assert "context: ./backend" in section
        assert "dockerfile: Dockerfile" in section
    assert 'user: "postgres"' in sections["db-init"]


def test_pem_permission_documentation_is_consistent_and_distinguishes_compose_mode() -> None:
    documents = {
        "ARM64_STAGING_DEPLOYMENT.md": _read("docs/production/ARM64_STAGING_DEPLOYMENT.md"),
        "GITHUB_APP_SETUP.md": _read("docs/production/GITHUB_APP_SETUP.md"),
        "STAGING_SECRETS_CHECKLIST.md": _read("docs/production/STAGING_SECRETS_CHECKLIST.md"),
        "docs/deployment/README.md": _read("docs/deployment/README.md"),
        "docs/deployment/RUNBOOK.md": _read("docs/deployment/RUNBOOK.md"),
    }
    for name, text in documents.items():
        lowered = text.lower()
        assert "10001:10001" in text, f"{name} is missing the verified runtime uid/gid"
        assert "0400" in text, f"{name} is missing host permission guidance"
        assert "rootless" in lowered, f"{name} is missing rootless Docker guidance"
        assert "userns-remap" in lowered or "user-namespace" in lowered, name
        assert "compose ignores" in lowered or "does not apply" in lowered, name
        assert "mode" in text, f"{name} is missing Compose mode explanation"
        assert "0444" not in text, f"{name} still advertises Compose mode 0444"
        assert "owned by the deployment operator" not in text, name

    combined = "\n".join(documents.values())
    assert "install -d -o root -g root -m 0700 /etc/cifi" in combined
    assert "install -o 10001 -g 10001 -m 0400" in combined
    assert "stat -c '%u:%g %a %n'" in combined
    assert "GITHUB_APP_ID" in combined
    assert "zero-byte" in combined
    assert "does not validate a real GitHub App integration" in combined
    assert "mapped host" in combined.lower()

    env_example = _read(".env.example")
    assert "10001:10001" in env_example
    assert "0400" in env_example
    assert "Compose ignores" in env_example
    assert "0444" not in env_example
    assert "mode:" not in env_example


def test_prod_compose_passes_r2_compatibility_settings_with_preserved_defaults() -> None:
    compose = _read("docker-compose.prod.yml")
    backend_env = compose.split("x-backend-env: &backend-env\n", 1)[1].split(
        "\nx-app-database-url:", 1
    )[0]
    assert "LOG_S3_SERVER_SIDE_ENCRYPTION: ${LOG_S3_SERVER_SIDE_ENCRYPTION:-true}" in backend_env
    assert (
        "AWS_REQUEST_CHECKSUM_CALCULATION: ${AWS_REQUEST_CHECKSUM_CALCULATION:-when_supported}"
        in backend_env
    )
    assert (
        "AWS_RESPONSE_CHECKSUM_VALIDATION: ${AWS_RESPONSE_CHECKSUM_VALIDATION:-when_supported}"
        in backend_env
    )
    # The application-level default for ordinary AWS S3/MinIO must stay enabled.
    assert "log_s3_server_side_encryption: bool = True" in _read("backend/app/core/config.py")
    env_example = _read(".env.example")
    assert "LOG_S3_SERVER_SIDE_ENCRYPTION=false" in env_example
    assert "AWS_REQUEST_CHECKSUM_CALCULATION=when_required" in env_example
    assert "AWS_RESPONSE_CHECKSUM_VALIDATION=when_required" in env_example
    assert "LOG_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com" in env_example
    assert "GITHUB_APP_PRIVATE_KEY_FILE=/etc/cifi/github_app.pem" in env_example
    assert "GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem" in env_example
    assert "RATE_LIMIT_TRUSTED_PROXY_HOPS=2" in env_example


def test_arm64_staging_deployment_doc_covers_required_sections() -> None:
    document = _read("docs/production/ARM64_STAGING_DEPLOYMENT.md")
    for heading in (
        "Deployment architecture",
        "Owner-approved constraints",
        "Existing Compose services and network boundaries",
        "ARM64 static compatibility evidence",
        "ARM64 runtime verification limitations",
        "Trusted proxy-hop configuration",
        "GitHub App PEM secret mounting",
        "Caddy and DuckDNS configuration plan",
        "Cloudflare R2 configuration",
        "Oracle VM prerequisites",
        "Host-only secrets and environment-variable contract",
        "First ARM64 deployment procedure",
        "Validation checklist",
        "Backup, rollback and teardown procedures",
        "Remaining blockers and approval gates",
    ):
        assert heading in document


def test_deployment_docs_exist_and_label_planned_controls() -> None:
    readme = _read("docs/deployment/README.md")
    runbook = _read("docs/deployment/RUNBOOK.md")
    assert "**Planned**" in readme
    assert "TLS terminates at an external reverse proxy" in readme
    assert "pg_dump" in runbook
    assert "recover_stale_investigations" in runbook
    assert "METRICS_BEARER_TOKEN" in runbook
