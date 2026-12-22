"""Small factory helpers for database-backed tests.

They only flush (never commit) so every test stays inside the rollback
transaction provided by the ``db_session`` fixture.
"""

from __future__ import annotations

import itertools
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models import (
    AccountType,
    GithubInstallation,
    InvestigationJob,
    InvestigationReport,
    Organization,
    OrganizationMember,
    OrganizationRole,
    Repository,
    User,
    WorkflowJob,
    WorkflowRun,
    WorkflowStep,
)

_counter = itertools.count(1)


def _n() -> int:
    return next(_counter)


def make_user(session: Session, login: str | None = None) -> User:
    n = _n()
    user = User(github_user_id=100_000 + n, login=login or f"user{n}")
    session.add(user)
    session.flush()
    return user


def make_organization(
    session: Session, owner: User, *, role: OrganizationRole = OrganizationRole.OWNER
) -> Organization:
    n = _n()
    organization = Organization(
        name=f"Org {n}",
        slug=f"org-{n}",
        github_account_id=200_000 + n,
        created_by_user_id=owner.id,
    )
    session.add(organization)
    session.flush()
    session.add(OrganizationMember(organization_id=organization.id, user_id=owner.id, role=role))
    session.flush()
    return organization


def make_installation(session: Session, organization: Organization) -> GithubInstallation:
    n = _n()
    installation = GithubInstallation(
        organization_id=organization.id,
        installation_id=300_000 + n,
        account_login=f"account{n}",
        account_type=AccountType.ORGANIZATION,
    )
    session.add(installation)
    session.flush()
    return installation


def make_repository(
    session: Session, installation: GithubInstallation, *, owner: str = "acme"
) -> Repository:
    n = _n()
    name = f"repo-{n}"
    repository = Repository(
        installation_id=installation.id,
        github_repository_id=400_000 + n,
        owner_login=owner,
        name=name,
        full_name=f"{owner}/{name}",
        default_branch="main",
    )
    session.add(repository)
    session.flush()
    return repository


def make_workflow_run(
    session: Session,
    repository: Repository,
    *,
    github_run_id: int | None = None,
    conclusion: str = "failure",
) -> WorkflowRun:
    n = _n()
    run = WorkflowRun(
        repository_id=repository.id,
        github_run_id=github_run_id or 500_000 + n,
        workflow_name="CI",
        head_branch="main",
        head_sha="a" * 40,
        event="push",
        status="completed",
        conclusion=conclusion,
        run_attempt=1,
        completed_at=datetime.now(UTC),
    )
    session.add(run)
    session.flush()
    return run


def make_workflow_job(session: Session, run: WorkflowRun) -> WorkflowJob:
    n = _n()
    job = WorkflowJob(
        workflow_run_id=run.id,
        github_job_id=600_000 + n,
        name=f"build-{n}",
        status="completed",
        conclusion="failure",
    )
    session.add(job)
    session.flush()
    return job


def make_workflow_step(session: Session, job: WorkflowJob, number: int = 1) -> WorkflowStep:
    step = WorkflowStep(
        workflow_job_id=job.id,
        number=number,
        name=f"step-{number}",
        status="completed",
        conclusion="failure",
    )
    session.add(step)
    session.flush()
    return step


def make_investigation(
    session: Session, run: WorkflowRun
) -> tuple[InvestigationJob, InvestigationReport]:
    job = InvestigationJob(workflow_run_id=run.id)
    session.add(job)
    session.flush()
    report = InvestigationReport(investigation_job_id=job.id, workflow_run_id=run.id)
    session.add(report)
    session.flush()
    return job, report
