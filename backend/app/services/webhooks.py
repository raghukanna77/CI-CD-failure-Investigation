"""GitHub webhook delivery processing and event handlers.

Every delivery is recorded once (unique ``delivery_id``) and handled in the
same transaction as the state change it causes. If handling raises an
unexpected exception the transaction rolls back, including the delivery row, so
GitHub's retry can process it again. Payload validation failures are recorded
as ``failed`` deliveries and acknowledged so GitHub stops retrying a payload
that our code cannot interpret.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.enums import AccountType, WebhookStatus
from app.models.github import Repository
from app.models.webhook import WebhookDelivery
from app.models.workflow import WorkflowJob, WorkflowRun, WorkflowStep
from app.repositories.github_installations import (
    get_installation_by_github_id,
    list_repositories_by_github_id,
)
from app.schemas.webhooks import (
    InstallationEventPayload,
    InstallationRepositoriesEventPayload,
    RepositoryData,
    WorkflowJobEventPayload,
    WorkflowRunData,
    WorkflowRunEventPayload,
    WorkflowStepData,
)

logger = logging.getLogger(__name__)

ModelT = TypeVar("ModelT", bound=BaseModel)


class WebhookPayloadError(Exception):
    """Signed payload that does not match the expected GitHub shape."""


@dataclass(frozen=True)
class WebhookOutcome:
    delivery: WebhookDelivery | None
    duplicate: bool


def process_webhook_delivery(
    db: Session, *, event_type: str, delivery_id: str, payload: dict
) -> WebhookOutcome:
    action, repository_full_name = _summarise_payload(payload)
    row = WebhookDelivery(
        delivery_id=delivery_id,
        event_type=event_type,
        action=action,
        repository_full_name=repository_full_name,
        payload=payload,
        status=WebhookStatus.PROCESSING,
        attempts=1,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        logger.info("Duplicate webhook delivery ignored (delivery_id=%s)", delivery_id)
        return WebhookOutcome(delivery=None, duplicate=True)

    try:
        status = dispatch_event(db, event_type=event_type, payload=payload)
    except WebhookPayloadError as exc:
        row.status = WebhookStatus.FAILED
        row.error_message = str(exc)[:500]
        row.processed_at = datetime.now(UTC)
        db.commit()
        logger.warning(
            "Webhook delivery failed validation (delivery_id=%s, event=%s): %s",
            delivery_id,
            event_type,
            exc,
        )
        return WebhookOutcome(delivery=row, duplicate=False)
    except Exception:
        db.rollback()
        logger.exception(
            "Webhook delivery raised an unexpected error (delivery_id=%s, event=%s)",
            delivery_id,
            event_type,
        )
        raise

    row.status = status
    row.processed_at = datetime.now(UTC)
    db.commit()
    logger.info(
        "Webhook delivery handled (delivery_id=%s, event=%s, status=%s)",
        delivery_id,
        event_type,
        status.value,
    )
    return WebhookOutcome(delivery=row, duplicate=False)


def dispatch_event(db: Session, *, event_type: str, payload: dict) -> WebhookStatus:
    if event_type == "ping":
        return WebhookStatus.PROCESSED
    handler = _HANDLERS.get(event_type)
    if handler is None:
        return WebhookStatus.IGNORED
    return handler(db, payload)


# PEP 695 generic syntax (UP047) is avoided here because Bandit's AST parser
# cannot parse it and skips the whole file; a TypeVar keeps static analysis and
# Bandit coverage.
def _parse(model: type[ModelT], payload: dict) -> ModelT:  # noqa: UP047
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        # Only field locations are reported: values may contain sensitive data.
        fields = ", ".join(
            ".".join(str(part) for part in error["loc"]) for error in exc.errors()[:5]
        )
        raise WebhookPayloadError(f"Invalid {model.__name__} payload (fields: {fields})") from None


def _handle_installation(db: Session, payload: dict) -> WebhookStatus:
    event = _parse(InstallationEventPayload, payload)
    installation = get_installation_by_github_id(db, event.installation.id)
    if installation is None:
        return WebhookStatus.IGNORED

    if event.action == "deleted":
        db.delete(installation)
        db.flush()
        return WebhookStatus.PROCESSED
    if event.action in ("created", "unsuspend"):
        installation.account_login = _clean(event.installation.account.login, 255)
        installation.account_type = (
            AccountType.USER
            if event.installation.account.type.lower() == "user"
            else AccountType.ORGANIZATION
        )
        installation.suspended_at = None
        db.flush()
        return WebhookStatus.PROCESSED
    if event.action == "suspend":
        installation.suspended_at = _as_utc(event.installation.suspended_at) or datetime.now(UTC)
        db.flush()
        return WebhookStatus.PROCESSED
    return WebhookStatus.IGNORED


def _handle_installation_repositories(db: Session, payload: dict) -> WebhookStatus:
    event = _parse(InstallationRepositoriesEventPayload, payload)
    installation = get_installation_by_github_id(db, event.installation.id)
    if installation is None:
        return WebhookStatus.IGNORED

    existing = list_repositories_by_github_id(db, installation.id)
    if event.action == "added":
        for repo in event.repositories_added:
            owner_login = _owner_from(repo)
            row = existing.get(repo.id)
            if row is None:
                db.add(
                    Repository(
                        installation_id=installation.id,
                        github_repository_id=repo.id,
                        owner_login=owner_login,
                        name=_clean(repo.name, 255),
                        full_name=_clean(repo.full_name, 511),
                        default_branch=_optional_clean(repo.default_branch, 255),
                        language=_optional_clean(repo.language, 100),
                        private=repo.private,
                        archived=repo.archived,
                        monitoring_enabled=False,
                    )
                )
            else:
                row.owner_login = owner_login
                row.name = _clean(repo.name, 255)
                row.full_name = _clean(repo.full_name, 511)
                if repo.default_branch is not None:
                    row.default_branch = _clean(repo.default_branch, 255)
                if repo.language is not None:
                    row.language = _clean(repo.language, 100)
                row.private = repo.private
                row.archived = repo.archived
        db.flush()
        return WebhookStatus.PROCESSED
    if event.action == "removed":
        for repo in event.repositories_removed:
            row = existing.get(repo.id)
            if row is not None:
                db.delete(row)
        db.flush()
        return WebhookStatus.PROCESSED
    return WebhookStatus.IGNORED


def _handle_workflow_run(db: Session, payload: dict) -> WebhookStatus:
    event = _parse(WorkflowRunEventPayload, payload)
    repository = _resolve_repository(db, event.installation.id, event.repository.id)
    if repository is None:
        return WebhookStatus.IGNORED

    run_data = event.workflow_run
    row = _find_run(db, repository.id, run_data.id, run_data.run_attempt)
    if row is None:
        row = WorkflowRun(
            repository_id=repository.id,
            github_run_id=run_data.id,
            run_attempt=run_data.run_attempt,
        )
        db.add(row)
    _apply_run_fields(row, run_data)
    db.flush()
    # Phase 11 will enqueue an investigation job here when the run completed
    # with a failure conclusion and the repository has monitoring enabled.
    return WebhookStatus.PROCESSED


def _apply_run_fields(row: WorkflowRun, run_data: WorkflowRunData) -> None:
    if run_data.workflow_id is not None:
        row.workflow_id = run_data.workflow_id
    if run_data.name is not None:
        row.workflow_name = _clean(run_data.name, 255)
    if run_data.head_branch is not None:
        row.head_branch = _clean(run_data.head_branch, 255)
    if run_data.head_sha is not None:
        row.head_sha = _clean(run_data.head_sha, 64)
    if run_data.event is not None:
        row.event = _clean(run_data.event, 64)
    if run_data.status is not None:
        row.status = _clean(run_data.status, 32)
    if run_data.conclusion is not None:
        row.conclusion = _clean(run_data.conclusion, 32)
    if run_data.html_url is not None:
        row.html_url = run_data.html_url[:2048]
    if run_data.actor is not None and run_data.actor.login:
        row.actor_login = _clean(run_data.actor.login, 255)

    started = _as_utc(run_data.run_started_at)
    if started is not None:
        row.run_started_at = started
        row.started_at = started

    completed = _as_utc(run_data.completed_at)
    if completed is None and run_data.status == "completed":
        completed = _as_utc(run_data.updated_at)
    if completed is not None:
        row.completed_at = completed

    reference_start = row.run_started_at or row.started_at or _as_utc(run_data.created_at)
    if row.completed_at is not None and reference_start is not None:
        delta = int((row.completed_at - reference_start).total_seconds())
        row.duration_seconds = min(max(delta, 0), 2_147_483_647)


def _handle_workflow_job(db: Session, payload: dict) -> WebhookStatus:
    event = _parse(WorkflowJobEventPayload, payload)
    repository = _resolve_repository(db, event.installation.id, event.repository.id)
    if repository is None:
        return WebhookStatus.IGNORED

    job_data = event.workflow_job
    run = _find_run(db, repository.id, job_data.run_id, job_data.run_attempt)
    if run is None:
        # workflow_job events can arrive before workflow_run; keep a placeholder
        # row so job details are not lost. A later workflow_run event fills it.
        run = WorkflowRun(
            repository_id=repository.id,
            github_run_id=job_data.run_id,
            run_attempt=job_data.run_attempt,
        )
        db.add(run)
        db.flush()

    job = db.scalar(
        select(WorkflowJob).where(
            WorkflowJob.workflow_run_id == run.id,
            WorkflowJob.github_job_id == job_data.id,
        )
    )
    if job is None:
        job = WorkflowJob(
            workflow_run_id=run.id,
            github_job_id=job_data.id,
            name=_clean(job_data.name, 255),
        )
        db.add(job)
        db.flush()
    else:
        job.name = _clean(job_data.name, 255)

    if job_data.status is not None:
        job.status = _clean(job_data.status, 32)
    if job_data.conclusion is not None:
        job.conclusion = _clean(job_data.conclusion, 32)
    if job_data.started_at is not None:
        job.started_at = _as_utc(job_data.started_at)
    if job_data.completed_at is not None:
        job.completed_at = _as_utc(job_data.completed_at)
    if job_data.runner_name is not None:
        job.runner_name = _clean(job_data.runner_name, 255)
    if job_data.runner_group_name is not None:
        job.runner_group_name = _clean(job_data.runner_group_name, 255)
    if job_data.labels is not None:
        job.labels = [_clean(label, 100) for label in job_data.labels][:50]
    if job_data.steps is not None:
        _upsert_steps(db, job, job_data.steps)
    db.flush()
    return WebhookStatus.PROCESSED


def _upsert_steps(db: Session, job: WorkflowJob, steps: list[WorkflowStepData]) -> None:
    existing = {
        step.number: step
        for step in db.scalars(
            select(WorkflowStep).where(WorkflowStep.workflow_job_id == job.id)
        ).all()
    }
    for step_data in steps:
        step = existing.get(step_data.number)
        if step is None:
            step = WorkflowStep(
                workflow_job_id=job.id,
                number=step_data.number,
                name=_clean(step_data.name, 255),
            )
            db.add(step)
        else:
            step.name = _clean(step_data.name, 255)
        if step_data.status is not None:
            step.status = _clean(step_data.status, 32)
        if step_data.conclusion is not None:
            step.conclusion = _clean(step_data.conclusion, 32)
        if step_data.started_at is not None:
            step.started_at = _as_utc(step_data.started_at)
        if step_data.completed_at is not None:
            step.completed_at = _as_utc(step_data.completed_at)


def _find_run(
    db: Session, repository_id: uuid.UUID, github_run_id: int, run_attempt: int
) -> WorkflowRun | None:
    return db.scalar(
        select(WorkflowRun).where(
            WorkflowRun.repository_id == repository_id,
            WorkflowRun.github_run_id == github_run_id,
            WorkflowRun.run_attempt == run_attempt,
        )
    )


def _resolve_repository(db: Session, installation_id: int, repository_id: int) -> Repository | None:
    installation = get_installation_by_github_id(db, installation_id)
    if installation is None:
        return None
    return db.scalar(
        select(Repository).where(
            Repository.installation_id == installation.id,
            Repository.github_repository_id == repository_id,
        )
    )


def _summarise_payload(payload: dict) -> tuple[str | None, str | None]:
    action = payload.get("action")
    action_value = _clean(action, 64) if isinstance(action, str) and action else None
    repository = payload.get("repository")
    full_name = repository.get("full_name") if isinstance(repository, dict) else None
    repository_value = _clean(full_name, 511) if isinstance(full_name, str) and full_name else None
    return action_value, repository_value


def _owner_from(repo: RepositoryData) -> str:
    if repo.owner is not None and repo.owner.login:
        return _clean(repo.owner.login, 255)
    return _clean(repo.full_name.split("/", 1)[0], 255)


def _clean(value: str, max_length: int) -> str:
    return value[:max_length]


def _optional_clean(value: str | None, max_length: int) -> str | None:
    return value[:max_length] if value is not None else None


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


_HANDLERS = {
    "installation": _handle_installation,
    "installation_repositories": _handle_installation_repositories,
    "workflow_run": _handle_workflow_run,
    "workflow_job": _handle_workflow_job,
}
