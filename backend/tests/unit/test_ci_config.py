"""Static invariants for CI/CD configuration (Phase 18).

These tests keep the workflow least-privilege, pinned, and complete without
needing network access or a GitHub token. Actual workflow execution is recorded
in ``docs/ci-cd/README.md`` and ``DEVELOPMENT_PROGRESS.md``.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW_PATH = ".github/workflows/ci.yml"
CODEQL_WORKFLOW_PATH = ".github/workflows/codeql.yml"
DEPENDABOT_PATH = ".github/dependabot.yml"
GITLEAKS_CONFIG_PATH = ".gitleaks.toml"
CI_DOCS_PATH = "docs/ci-cd/README.md"
REQUIRED_CHECKS = (
    "Workflow lint",
    "Backend checks",
    "Frontend checks",
    "Security scans",
    "Container build and scan",
    "Playwright E2E",
)
PINNED_ACTIONS = {
    "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
    "actions/dependency-review-action@bbc44d14a204704ccc493733616cd1e93a0321ec",
    "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce",
    "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
    "astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951",
    "docker/setup-buildx-action@f87e5991a6d7451dcb8d9637bfbc97413f497069",
    "docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc",
}


def _read(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


def test_workflow_is_read_only_sha_pinned_and_never_uses_untrusted_triggers() -> None:
    workflow = _read(WORKFLOW_PATH)
    assert "permissions:\n  contents: read\n" in workflow
    assert "pull_request_target" not in workflow
    assert "${{ secrets." not in workflow
    assert "write-all" not in workflow

    uses = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", workflow, flags=re.MULTILINE)
    assert uses
    for ref in uses:
        assert re.fullmatch(r"[a-z0-9_.-]+/[a-z0-9_.-]+@[0-9a-f]{40}", ref), ref
    assert set(uses) == PINNED_ACTIONS
    assert uses.count("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1") == 6
    assert workflow.count("persist-credentials: false") == 6


def test_workflow_runs_all_required_checks_with_expected_triggers() -> None:
    workflow = _read(WORKFLOW_PATH)
    for check in REQUIRED_CHECKS:
        assert f"    name: {check}\n" in workflow, check
    for trigger in (
        "push:\n    branches: [main]",
        "pull_request:\n    branches: [main]",
        "schedule:",
        'cron: "17 3 * * 1"',
        "workflow_dispatch:",
        "concurrency:",
        "cancel-in-progress: ${{ github.event_name == 'pull_request' }}",
    ):
        assert trigger in workflow, trigger
    assert workflow.count("image: postgres:16-alpine@sha256:") == 2
    assert workflow.count("image: redis:7-alpine@sha256:") == 2


def test_backend_and_frontend_gates_match_documented_commands() -> None:
    workflow = _read(WORKFLOW_PATH)
    for command in (
        "uv sync --frozen --extra s3",
        "uv run ruff format --check app tests scripts",
        "uv run ruff check app tests scripts",
        "uv run mypy app",
        "uv run alembic upgrade head",
        "uv run alembic check",
        "scripts/export_openapi.py",
        "diff -u ../docs/api/openapi.json",
        'uv run pytest -o addopts="" -q',
        "npm ci",
        "npm run typecheck",
        "npm run lint",
        "npm test",
        "npm run build",
        "npm audit --audit-level=high",
        "npx playwright install --with-deps chromium",
        "npm run test:e2e",
    ):
        assert command in workflow, command
    # Ephemeral CI test secret is generated at runtime, never committed.
    assert "openssl rand -hex 32" in workflow
    # E2E failure diagnostics exclude the seeded fixture token file.
    assert "frontend/e2e/.tmp/*.log" in workflow
    assert "frontend/e2e/.tmp/fixtures.json" not in workflow


def test_security_and_container_jobs_use_pinned_scanners_and_fail_closed() -> None:
    workflow = _read(WORKFLOW_PATH)
    for digest in (
        "actions/dependency-review-action@bbc44d14a204704ccc493733616cd1e93a0321ec",
        "zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f",
        "semgrep/semgrep@sha256:2408c330d17e5454690bb878ecbe48161ca20dca131c763128f0dc4b01e27d40",
        "aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36",
        "rhysd/actionlint@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667",
    ):
        assert digest in workflow, digest
    for needle in (
        "--config /repo/.gitleaks.toml --redact --no-banner --exit-code 1",
        "--metrics=off --disable-version-check --error",
        "--config p/python --config p/secrets --config p/typescript",
        "backend/app backend/scripts frontend/src",
        "--with bandit==1.9.4 bandit -q -r app",
        "--with pip-audit==2.10.1 pip-audit",
        "--format cyclonedx",
        "--scanners vuln --severity HIGH,CRITICAL --ignore-unfixed",
        "--timeout 15m",
        "--exit-code 1 --no-progress",
        "if-no-files-found: ignore",
    ):
        assert needle in workflow, needle
    assert workflow.count("load: true") == 2
    assert workflow.count("push: false") == 2
    assert "push: true" not in workflow
    assert "docker push" not in workflow


def test_dependency_review_runs_only_for_prs_and_codeql_is_least_privilege_pinned() -> None:
    workflow = _read(WORKFLOW_PATH)
    assert "if: github.event_name == 'pull_request'" in workflow
    assert "fail-on-severity: high" in workflow
    assert "show-patched-versions: true" in workflow
    assert "pull_request_target" not in workflow

    codeql = _read(CODEQL_WORKFLOW_PATH)
    assert "permissions:\n  contents: read\n" in codeql
    assert "security-events: write" in codeql
    assert "pull_request_target" not in codeql
    assert "${{ secrets." not in codeql
    assert "write-all" not in codeql
    assert "languages: ${{ matrix.language }}" in codeql
    assert "build-mode: none" in codeql
    uses = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", codeql, flags=re.MULTILINE)
    assert uses
    for ref in uses:
        assert re.fullmatch(r"[a-z0-9_.-]+(?:/[a-z0-9_.-]+)+@[0-9a-f]{40}", ref), ref
    assert set(uses) == {
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "github/codeql-action/init@536ab0cf61cdc964bbc218ac93b5274e7c297b2c",
        "github/codeql-action/analyze@536ab0cf61cdc964bbc218ac93b5274e7c297b2c",
    }
    assert codeql.count("persist-credentials: false") == 1


def test_gitleaks_keeps_default_rules_and_narrowly_allowlists_test_fixtures() -> None:
    config = _read(GITLEAKS_CONFIG_PATH)
    assert "useDefault = true" in config
    assert 'condition = "AND"' in config
    assert 'regexTarget = "line"' in config
    assert r"(^|/)backend/tests/unit/test_redaction\.py$" in config
    assert r"(^|/)frontend/e2e/run-e2e\.mjs$" in config
    assert r"(^|/)backend/tests/unit/test_ci_config\.py$" in config
    assert "regexes = [" in config
    assert "e2eSecretKey" in config
    assert "allowlist" in config.lower()
    assert ".env" not in config


def test_dependabot_covers_all_dependency_manifests() -> None:
    dependabot = _read(DEPENDABOT_PATH)
    assert dependabot.startswith("version: 2\n")
    assert 'package-ecosystem: "uv"' in dependabot
    assert 'package-ecosystem: "npm"' in dependabot
    assert 'package-ecosystem: "github-actions"' in dependabot
    assert dependabot.count('package-ecosystem: "docker"') == 2
    assert dependabot.count('package-ecosystem: "docker-compose"') == 1
    for directory in ('directory: "/backend"', 'directory: "/frontend"', 'directory: "/"'):
        assert directory in dependabot
    assert dependabot.count('interval: "weekly"') == 6
    assert 'update-types: ["minor", "patch"]' in dependabot


def test_ci_docs_document_checks_branch_protection_and_planned_cd() -> None:
    docs = _read(CI_DOCS_PATH)
    for check in REQUIRED_CHECKS:
        assert check in docs, check
    assert "Owner-reported configured (2026-12-27; not independently verified" in docs
    assert "Continuous deployment (Planned)" in docs
    assert "**Planned**" in docs
    assert ".gitleaks.toml" in docs
    assert "dependabot.yml" in docs
