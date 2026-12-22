"""Idempotent ingestion of workflow run, job and step metadata.

Both the webhook receiver and the pull-based GitHub sync call these helpers, so
the same ``(repository, github_run_id, run_attempt)`` and
``(workflow_run, github_job_id)`` uniqueness rules apply regardless of how the
data arrived.

Fields are only overwritten when the incoming payload provides them. Webhook
events are partial by design (for example ``workflow_job`` does not carry the
workflow name), and a later event may be older than data already stored.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.github import Repository
from app.models.workflow import WorkflowJob, WorkflowRun, WorkflowStep
from app.schemas.webhooks import WorkflowJobData, WorkflowRunData, WorkflowStepData


def find_workflow_run(
    db: Session, repository_id: uuid.UUID, github_run_id: int, run_attempt: int
) -> WorkflowRun | None:
    return db.scalar(
        select(WorkflowRun).where(
            WorkflowRun.repository_id == repository_id,
            WorkflowRun.github_run_id == github_run_id,
            WorkflowRun.run_attempt == run_attempt,
        )
    )


def upsert_workflow_run(db: Session, repository: Repository, data: WorkflowRunData) -> WorkflowRun:
    run = find_workflow_run(db, repository.id, data.id, data.run_attempt)
    if run is None:
        run = WorkflowRun(
            repository_id=repository.id,
            github_run_id=data.id,
            run_attempt=data.run_attempt,
        )
        db.add(run)
    _apply_run_fields(run, data)
    db.flush()
    return run


def upsert_workflow_job(db: Session, run: WorkflowRun, data: WorkflowJobData) -> WorkflowJob:
    job = db.scalar(
        select(WorkflowJob).where(
            WorkflowJob.workflow_run_id == run.id,
            WorkflowJob.github_job_id == data.id,
        )
    )
    if job is None:
        job = WorkflowJob(
            workflow_run_id=run.id,
            github_job_id=data.id,
            name=_clean(data.name, 255),
        )
        db.add(job)
        db.flush()
    else:
        job.name = _clean(data.name, 255)

    if data.status is not None:
        job.status = _clean(data.status, 32)
    if data.conclusion is not None:
        job.conclusion = _clean(data.conclusion, 32)
    if data.started_at is not None:
        job.started_at = _as_utc(data.started_at)
    if data.completed_at is not None:
        job.completed_at = _as_utc(data.completed_at)
    if data.runner_name is not None:
        job.runner_name = _clean(data.runner_name, 255)
    if data.runner_group_name is not None:
        job.runner_group_name = _clean(data.runner_group_name, 255)
    if data.labels is not None:
        job.labels = [_clean(label, 100) for label in data.labels][:50]
    if data.steps is not None:
        upsert_workflow_steps(db, job, data.steps)
    db.flush()
    return job


def upsert_workflow_steps(db: Session, job: WorkflowJob, steps: list[WorkflowStepData]) -> None:
    existing = {
        step.number: step
        for step in db.scalars(
            select(WorkflowStep).where(WorkflowStep.workflow_job_id == job.id)
        ).all()
    }
    for data in steps:
        step = existing.get(data.number)
        if step is None:
            step = WorkflowStep(
                workflow_job_id=job.id,
                number=data.number,
                name=_clean(data.name, 255),
            )
            db.add(step)
        else:
            step.name = _clean(data.name, 255)
        if data.status is not None:
            step.status = _clean(data.status, 32)
        if data.conclusion is not None:
            step.conclusion = _clean(data.conclusion, 32)
        if data.started_at is not None:
            step.started_at = _as_utc(data.started_at)
        if data.completed_at is not None:
            step.completed_at = _as_utc(data.completed_at)


def _apply_run_fields(run: WorkflowRun, data: WorkflowRunData) -> None:
    if data.workflow_id is not None:
        run.workflow_id = data.workflow_id
    if data.name is not None:
        run.workflow_name = _clean(data.name, 255)
    if data.head_branch is not None:
        run.head_branch = _clean(data.head_branch, 255)
    if data.head_sha is not None:
        run.head_sha = _clean(data.head_sha, 64)
    if data.event is not None:
        run.event = _clean(data.event, 64)
    if data.status is not None:
        run.status = _clean(data.status, 32)
    if data.conclusion is not None:
        run.conclusion = _clean(data.conclusion, 32)
    if data.html_url is not None:
        run.html_url = data.html_url[:2048]
    if data.actor is not None and data.actor.login:
        run.actor_login = _clean(data.actor.login, 255)

    started = _as_utc(data.run_started_at)
    if started is not None:
        run.run_started_at = started
        run.started_at = started

    completed = _as_utc(data.completed_at)
    if completed is None and data.status == "completed":
        completed = _as_utc(data.updated_at)
    if completed is not None:
        run.completed_at = completed

    reference_start = run.run_started_at or run.started_at or _as_utc(data.created_at)
    if run.completed_at is not None and reference_start is not None:
        delta = int((run.completed_at - reference_start).total_seconds())
        run.duration_seconds = min(max(delta, 0), 2_147_483_647)


def _clean(value: str, max_length: int) -> str:
    return value[:max_length]


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
