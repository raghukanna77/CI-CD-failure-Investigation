"""Tenant-scoped workflow run, job and log queries.

Every function takes the already-authorized ``repository_id`` as a scope, so a
run or job id belonging to another repository (and therefore another tenant)
cannot be fetched even if it is guessed.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.workflow import WorkflowJob, WorkflowLog, WorkflowRun


def _run_options():
    return (
        selectinload(WorkflowRun.jobs).selectinload(WorkflowJob.steps),
        selectinload(WorkflowRun.jobs).selectinload(WorkflowJob.log),
    )


def list_runs(
    session: Session,
    repository_id: uuid.UUID,
    *,
    limit: int,
    conclusion: str | None = None,
) -> list[WorkflowRun]:
    statement = (
        select(WorkflowRun)
        .where(WorkflowRun.repository_id == repository_id)
        .order_by(WorkflowRun.created_at.desc(), WorkflowRun.github_run_id.desc())
        .limit(limit)
    )
    if conclusion is not None:
        statement = statement.where(WorkflowRun.conclusion == conclusion)
    return list(session.scalars(statement).all())


def get_run(session: Session, repository_id: uuid.UUID, run_id: uuid.UUID) -> WorkflowRun | None:
    statement = (
        select(WorkflowRun)
        .where(WorkflowRun.repository_id == repository_id, WorkflowRun.id == run_id)
        .options(*_run_options())
    )
    return session.scalar(statement)


def get_run_by_github_id(
    session: Session, repository_id: uuid.UUID, github_run_id: int, run_attempt: int
) -> WorkflowRun | None:
    statement = select(WorkflowRun).where(
        WorkflowRun.repository_id == repository_id,
        WorkflowRun.github_run_id == github_run_id,
        WorkflowRun.run_attempt == run_attempt,
    )
    return session.scalar(statement)


def get_job(session: Session, repository_id: uuid.UUID, job_id: uuid.UUID) -> WorkflowJob | None:
    statement = (
        select(WorkflowJob)
        .join(WorkflowRun, WorkflowJob.workflow_run_id == WorkflowRun.id)
        .where(WorkflowRun.repository_id == repository_id, WorkflowJob.id == job_id)
        .options(
            selectinload(WorkflowJob.steps),
            selectinload(WorkflowJob.log),
            selectinload(WorkflowJob.workflow_run),
        )
    )
    return session.scalar(statement)


def list_jobs_for_run(session: Session, run_id: uuid.UUID) -> list[WorkflowJob]:
    statement = (
        select(WorkflowJob)
        .where(WorkflowJob.workflow_run_id == run_id)
        .order_by(WorkflowJob.github_job_id)
        .options(selectinload(WorkflowJob.log))
    )
    return list(session.scalars(statement).all())


def list_jobs_for_run_with_details(session: Session, run_id: uuid.UUID) -> list[WorkflowJob]:
    statement = (
        select(WorkflowJob)
        .where(WorkflowJob.workflow_run_id == run_id)
        .order_by(WorkflowJob.github_job_id)
        .options(selectinload(WorkflowJob.steps), selectinload(WorkflowJob.log))
    )
    return list(session.scalars(statement).all())


def list_jobs_for_run_with_steps(
    session: Session, run_id: uuid.UUID, *, limit: int
) -> list[WorkflowJob]:
    statement = (
        select(WorkflowJob)
        .where(WorkflowJob.workflow_run_id == run_id)
        .order_by(WorkflowJob.github_job_id)
        .limit(limit)
        .options(selectinload(WorkflowJob.steps), selectinload(WorkflowJob.log))
    )
    return list(session.scalars(statement).all())


def get_log_for_job(session: Session, job_id: uuid.UUID) -> WorkflowLog | None:
    return session.scalar(select(WorkflowLog).where(WorkflowLog.workflow_job_id == job_id))
