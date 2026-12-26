"""Prepare a deterministic, isolated database and fixture set for Playwright E2E.

The script never uses live GitHub credentials and never adds a test-only auth
bypass to the application. It:

1. Selects an isolated database whose name ends in ``_e2e`` (default
   ``cifi_e2e``; override with ``E2E_DATABASE_URL``), creating it if missing.
2. Runs Alembic migrations against that database.
3. Truncates all application tables.
4. Seeds users, organisation memberships, a GitHub installation, one repository,
   workflow runs/jobs/steps, stored sanitised logs, active server-side sessions
   and one deterministically classified report.
5. Writes a JSON fixture file containing IDs and *test-only* raw session tokens
   for Playwright; the tokens are never printed and the file is git-ignored.

It is meant to be run from ``backend/`` with the same E2E environment as the
API and Celery worker (``DATABASE_URL`` points at the E2E database,
``SECRET_KEY`` is a non-production E2E value, and
``LOG_STORAGE_LOCAL_ROOT`` is the shared E2E log directory).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from alembic import command  # noqa: E402
from app.core.config import Settings, get_settings  # noqa: E402
from app.models.enums import AccountType, OrganizationRole  # noqa: E402
from app.models.github import GithubInstallation, Repository  # noqa: E402
from app.models.organization import Organization, OrganizationMember  # noqa: E402
from app.models.session import UserSession  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.workflow import (  # noqa: E402
    WorkflowJob,
    WorkflowLog,
    WorkflowRun,
    WorkflowStep,
)
from app.security.redaction import sanitize_log  # noqa: E402
from app.security.tokens import generate_token, hash_token  # noqa: E402
from app.services.investigations import classify_run  # noqa: E402
from app.services.workflow_logs import storage_key_for  # noqa: E402
from app.storage.logs import build_log_storage  # noqa: E402

DEFAULT_OUTPUT = PROJECT_ROOT / "frontend" / "e2e" / ".tmp" / "fixtures.json"
SAFE_DATABASE_NAME = re.compile(r"^[a-z0-9_]+_(e2e|test)$")

FAILED_LOG = """\
runner: ubuntu-latest
::group::Install dependencies
python -m pip install -r requirements.txt
Collecting requests==2.32.3
ERROR: Could not find a version that satisfies the requirement requests==2.32.3
::endgroup::
::group::Run tests
Traceback (most recent call last):
  File "tests/test_api.py", line 3, in <module>
    import requests
ModuleNotFoundError: No module named 'requests'
<script>window.__xss = true</script>
<img src=x onerror="window.__xss = true">
::error::Process completed with exit code 1.
::endgroup::
"""

SUCCESS_LOG = """\
runner: ubuntu-latest
python -m pip install -r requirements.txt
Successfully installed requests==2.32.3
pytest -q
12 passed in 0.84s
"""


def _e2e_database_url(base: Settings) -> str:
    override = os.getenv("E2E_DATABASE_URL", "").strip()
    if override:
        url = make_url(override)
    else:
        base_url = make_url(base.sqlalchemy_url)
        url = base_url.set(database="cifi_e2e")

    if not url.drivername.startswith("postgresql"):
        raise RuntimeError("E2E_DATABASE_URL must be a PostgreSQL URL")
    if url.database is None or not SAFE_DATABASE_NAME.fullmatch(url.database):
        raise RuntimeError(
            "Refusing to seed: E2E database name must match "
            "'[a-z0-9_]+_(e2e|test)' (for example cifi_e2e)"
        )
    return url.render_as_string(hide_password=False)


def _ensure_database_exists(database_url: str) -> None:
    url = make_url(database_url)
    if url.database is None:
        raise RuntimeError("E2E database URL has no database name")
    maintenance = url.set(database="postgres")
    engine = create_engine(maintenance, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": url.database},
            ).scalar()
            if not exists:
                # The database name was validated against SAFE_DATABASE_NAME
                # before connecting, so quoting it as an identifier is safe.
                connection.exec_driver_sql(f'CREATE DATABASE "{url.database}"')
    finally:
        engine.dispose()


def _run_migrations() -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(config, "head")


def _truncate_all(engine: Any) -> None:
    from app.db.base import Base

    table_names = ", ".join(f'"{table}"' for table in Base.metadata.tables)
    # Table names come from SQLAlchemy metadata (trusted, fixed identifiers),
    # never from user input.
    with engine.begin() as connection:
        connection.exec_driver_sql(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE")


def _add_session(
    db: Session,
    *,
    user: User,
    now: datetime,
    ttl_seconds: int,
) -> str:
    raw_token = generate_token()
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=now + timedelta(seconds=ttl_seconds),
            ip_address="127.0.0.1",
            user_agent="playwright-e2e",
        )
    )
    return raw_token


def _create_run(
    db: Session,
    *,
    repository: Repository,
    github_run_id: int,
    workflow_id: int,
    workflow_name: str,
    branch: str,
    conclusion: str,
    started_at: datetime,
    completed_at: datetime,
    duration_seconds: int,
    actor_login: str,
    job_name: str,
    job_result: str,
) -> tuple[WorkflowRun, WorkflowJob]:
    run = WorkflowRun(
        repository_id=repository.id,
        github_run_id=github_run_id,
        workflow_id=workflow_id,
        workflow_name=workflow_name,
        head_branch=branch,
        head_sha="a" * 40,
        event="push",
        status="completed",
        conclusion=conclusion,
        run_attempt=1,
        run_started_at=started_at,
        started_at=started_at,
        completed_at=completed_at,
        duration_seconds=duration_seconds,
        html_url=f"https://github.com/acme/api/actions/runs/{github_run_id}",
        actor_login=actor_login,
    )
    db.add(run)
    db.flush()

    job = WorkflowJob(
        workflow_run_id=run.id,
        github_job_id=github_run_id * 10 + 1,
        name=job_name,
        status="completed",
        conclusion=job_result,
        started_at=started_at,
        completed_at=completed_at,
        runner_name="GitHub Actions 2",
        runner_group_name="Default",
        labels=["ubuntu-latest"],
    )
    db.add(job)
    db.flush()

    steps = (
        (1, "Checkout", "success"),
        (2, "Run tests", job_result),
    )
    for number, name, step_conclusion in steps:
        db.add(
            WorkflowStep(
                workflow_job_id=job.id,
                number=number,
                name=name,
                status="completed",
                conclusion=step_conclusion,
                started_at=started_at,
                completed_at=completed_at,
            )
        )
    db.flush()
    return run, job


def _store_log(
    db: Session,
    *,
    settings: Settings,
    repository: Repository,
    job: WorkflowJob,
    raw_text: str,
    now: datetime,
) -> None:
    storage = build_log_storage(settings)
    sanitized = sanitize_log(raw_text, max_lines=settings.log_max_lines)
    stored = sanitized.text.encode("utf-8")
    key = storage_key_for(repository.id, job.id)
    storage.save(key, stored)
    db.add(
        WorkflowLog(
            workflow_job_id=job.id,
            storage_key=key,
            size_bytes=len(stored),
            sha256=hashlib.sha256(stored).hexdigest(),
            redaction_version=sanitized.version,
            content_type="text/plain",
            is_truncated=sanitized.truncated,
            fetched_at=now,
            expires_at=now + timedelta(days=settings.log_retention_days),
        )
    )
    db.flush()


def seed(output_path: Path) -> dict[str, Any]:
    base_settings = Settings()
    e2e_url = _e2e_database_url(base_settings)

    # Ensure Alembic and any cached Settings resolve to the E2E database.
    os.environ["DATABASE_URL"] = e2e_url
    get_settings.cache_clear()
    settings = get_settings()
    if settings.database_url.get_secret_value() != e2e_url:
        raise RuntimeError("Failed to point settings at the E2E database")

    _ensure_database_exists(e2e_url)
    _run_migrations()

    engine = create_engine(settings.sqlalchemy_url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    now = datetime.now(UTC)
    try:
        _truncate_all(engine)
        with factory() as db:
            developer = User(
                github_user_id=910_001,
                login="devuser",
                name="Dev User",
                email="dev@example.test",
                last_login_at=now,
            )
            viewer = User(
                github_user_id=910_002,
                login="vieweruser",
                name="Viewer User",
                email="viewer@example.test",
                last_login_at=now,
            )
            db.add_all([developer, viewer])
            db.flush()

            organization = Organization(
                name="Acme E2E",
                slug="acme-e2e",
                github_account_id=910_000,
                created_by_user_id=developer.id,
            )
            db.add(organization)
            db.flush()
            db.add_all(
                [
                    OrganizationMember(
                        organization_id=organization.id,
                        user_id=developer.id,
                        role=OrganizationRole.DEVELOPER,
                    ),
                    OrganizationMember(
                        organization_id=organization.id,
                        user_id=viewer.id,
                        role=OrganizationRole.VIEWER,
                    ),
                ]
            )
            db.flush()

            installation = GithubInstallation(
                organization_id=organization.id,
                installation_id=777_001,
                account_login="acme",
                account_type=AccountType.ORGANIZATION,
            )
            db.add(installation)
            db.flush()
            repository = Repository(
                installation_id=installation.id,
                github_repository_id=880_001,
                owner_login="acme",
                name="api",
                full_name="acme/api",
                default_branch="main",
                language="Python",
                private=True,
                archived=False,
                monitoring_enabled=False,
            )
            db.add(repository)
            db.flush()

            developer_token = _add_session(
                db,
                user=developer,
                now=now,
                ttl_seconds=settings.session_ttl_seconds,
            )
            viewer_token = _add_session(
                db,
                user=viewer,
                now=now,
                ttl_seconds=settings.session_ttl_seconds,
            )
            db.flush()

            baseline_start = now - timedelta(hours=3)
            baseline, baseline_job = _create_run(
                db,
                repository=repository,
                github_run_id=5000,
                workflow_id=9001,
                workflow_name="CI Baseline",
                branch="main",
                conclusion="success",
                started_at=baseline_start,
                completed_at=baseline_start + timedelta(seconds=64),
                duration_seconds=64,
                actor_login="devuser",
                job_name="tests",
                job_result="success",
            )
            _store_log(
                db,
                settings=settings,
                repository=repository,
                job=baseline_job,
                raw_text=SUCCESS_LOG,
                now=now,
            )

            failed_start = now - timedelta(hours=1)
            reported_run, reported_job = _create_run(
                db,
                repository=repository,
                github_run_id=5001,
                workflow_id=9001,
                workflow_name="CI Report",
                branch="feature/report",
                conclusion="failure",
                started_at=failed_start,
                completed_at=failed_start + timedelta(seconds=42),
                duration_seconds=42,
                actor_login="devuser",
                job_name="tests",
                job_result="failure",
            )
            _store_log(
                db,
                settings=settings,
                repository=repository,
                job=reported_job,
                raw_text=FAILED_LOG,
                now=now,
            )

            queued_start = now - timedelta(minutes=20)
            queued_run, queued_job = _create_run(
                db,
                repository=repository,
                github_run_id=5002,
                workflow_id=9001,
                workflow_name="CI Queued",
                branch="feature/queued",
                conclusion="failure",
                started_at=queued_start,
                completed_at=queued_start + timedelta(seconds=39),
                duration_seconds=39,
                actor_login="devuser",
                job_name="tests",
                job_result="failure",
            )
            _store_log(
                db,
                settings=settings,
                repository=repository,
                job=queued_job,
                raw_text=FAILED_LOG,
                now=now,
            )

            db.commit()

            # Persist one report through the real deterministic engine for the
            # "existing report" flows; queued_run intentionally has no report
            # or investigation job so the Playwright test triggers the real
            # Celery queue -> worker -> report path.
            report = classify_run(
                db,
                storage=build_log_storage(settings),
                settings=settings,
                run=reported_run,
                force=False,
                now=now,
            )
            db.commit()

            fixtures: dict[str, Any] = {
                "organization_id": str(organization.id),
                "organization_name": organization.name,
                "repository_id": str(repository.id),
                "repository_full_name": repository.full_name,
                "developer_token": developer_token,
                "viewer_token": viewer_token,
                "runs": {
                    "baseline": {
                        "id": str(baseline.id),
                        "github_run_id": baseline.github_run_id,
                        "workflow_name": baseline.workflow_name,
                    },
                    "with_report": {
                        "id": str(reported_run.id),
                        "github_run_id": reported_run.github_run_id,
                        "workflow_name": reported_run.workflow_name,
                    },
                    "queued": {
                        "id": str(queued_run.id),
                        "github_run_id": queued_run.github_run_id,
                        "workflow_name": queued_run.workflow_name,
                    },
                },
                "pre_report_category": str(report.primary_category),
            }
    finally:
        engine.dispose()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(fixtures, indent=2) + "\n", encoding="utf-8")
    os.chmod(output_path, 0o600)
    return fixtures


def main() -> None:
    output = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_OUTPUT
    fixtures = seed(output)
    print(
        "Seeded E2E fixtures: "
        f"org={fixtures['organization_id']} repo={fixtures['repository_id']} "
        f"runs={len(fixtures['runs'])} -> {output}"
    )


if __name__ == "__main__":
    main()
