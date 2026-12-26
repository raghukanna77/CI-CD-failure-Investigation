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
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.analysis.comparison import FAILED_CONCLUSIONS
from app.core.config import Settings
from app.core.metrics import record_webhook_event
from app.models.enums import AccountType, WebhookStatus
from app.models.github import Repository
from app.models.webhook import WebhookDelivery
from app.models.workflow import WorkflowRun
from app.orchestration.dispatcher import InvestigationTask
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
)
from app.services.audit import record_audit
from app.services.investigation_jobs import enqueue_investigation
from app.services.workflow_ingestion import (
    find_workflow_run,
    upsert_workflow_job,
    upsert_workflow_run,
)

logger = logging.getLogger(__name__)

ModelT = TypeVar("ModelT", bound=BaseModel)


class WebhookPayloadError(Exception):
    """Signed payload that does not match the expected GitHub shape."""


@dataclass(frozen=True)
class WebhookOutcome:
    delivery: WebhookDelivery | None
    duplicate: bool
    pending_tasks: tuple[InvestigationTask, ...] = ()


def process_webhook_delivery(
    db: Session,
    *,
    event_type: str,
    delivery_id: str,
    payload: dict,
    settings: Settings | None = None,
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
    pending: list[InvestigationTask] = []
    db.info["pending_investigation_tasks"] = pending
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        db.info.pop("pending_investigation_tasks", None)
        record_webhook_event(event_type, "duplicate")
        logger.info("Duplicate webhook delivery ignored (delivery_id=%s)", delivery_id)
        return WebhookOutcome(delivery=None, duplicate=True)

    try:
        status = dispatch_event(db, event_type=event_type, payload=payload, settings=settings)
    except WebhookPayloadError as exc:
        row.status = WebhookStatus.FAILED
        row.error_message = str(exc)[:500]
        row.processed_at = datetime.now(UTC)
        db.commit()
        db.info.pop("pending_investigation_tasks", None)
        record_webhook_event(event_type, "failed")
        logger.warning(
            "Webhook delivery failed validation (delivery_id=%s, event=%s): %s",
            delivery_id,
            event_type,
            exc,
        )
        return WebhookOutcome(delivery=row, duplicate=False)
    except Exception:
        db.rollback()
        db.info.pop("pending_investigation_tasks", None)
        record_webhook_event(event_type, "error")
        logger.exception(
            "Webhook delivery raised an unexpected error (delivery_id=%s, event=%s)",
            delivery_id,
            event_type,
        )
        raise

    row.status = status
    row.processed_at = datetime.now(UTC)
    db.commit()
    pending_tasks = tuple(pending)
    db.info.pop("pending_investigation_tasks", None)
    record_webhook_event(event_type, status.value)
    logger.info(
        "Webhook delivery handled (delivery_id=%s, event=%s, status=%s)",
        delivery_id,
        event_type,
        status.value,
    )
    return WebhookOutcome(delivery=row, duplicate=False, pending_tasks=pending_tasks)


def dispatch_event(
    db: Session,
    *,
    event_type: str,
    payload: dict,
    settings: Settings | None = None,
) -> WebhookStatus:
    if event_type == "ping":
        return WebhookStatus.PROCESSED
    handler = _HANDLERS.get(event_type)
    if handler is None:
        return WebhookStatus.IGNORED
    return handler(db, payload, settings)


def _parse(model: type[ModelT], payload: dict) -> ModelT:  # noqa: UP047
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        # Only field locations are reported: values may contain sensitive data.
        fields = ", ".join(
            ".".join(str(part) for part in error["loc"]) for error in exc.errors()[:5]
        )
        raise WebhookPayloadError(f"Invalid {model.__name__} payload (fields: {fields})") from None


def _handle_installation(db: Session, payload: dict, settings: Settings | None) -> WebhookStatus:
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


def _handle_installation_repositories(
    db: Session, payload: dict, settings: Settings | None
) -> WebhookStatus:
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


def _handle_workflow_run(db: Session, payload: dict, settings: Settings | None) -> WebhookStatus:
    event = _parse(WorkflowRunEventPayload, payload)
    repository = _resolve_repository(db, event.installation.id, event.repository.id)
    if repository is None:
        return WebhookStatus.IGNORED

    run = upsert_workflow_run(db, repository, event.workflow_run)
    if settings is not None and _should_auto_investigate(repository, run, settings):
        result = enqueue_investigation(db, run=run, settings=settings)
        if result.task is not None:
            pending = db.info.setdefault("pending_investigation_tasks", [])
            pending.append(result.task)
            record_audit(
                db,
                action="investigation.queued",
                organization_id=repository.installation.organization_id,
                resource_type="workflow_run",
                resource_id=run.id,
                context={
                    "source": "webhook",
                    "force": False,
                    "job_id": str(result.job.id),
                    "published": True,
                },
            )
    return WebhookStatus.PROCESSED


def _should_auto_investigate(
    repository: Repository,
    run: WorkflowRun,
    settings: Settings,
) -> bool:
    return bool(
        settings.celery_enabled
        and repository.monitoring_enabled
        and repository.installation.suspended_at is None
        and run.status == "completed"
        and (run.conclusion or "") in FAILED_CONCLUSIONS
    )


def _handle_workflow_job(db: Session, payload: dict, settings: Settings | None) -> WebhookStatus:
    event = _parse(WorkflowJobEventPayload, payload)
    repository = _resolve_repository(db, event.installation.id, event.repository.id)
    if repository is None:
        return WebhookStatus.IGNORED

    job_data = event.workflow_job
    run = find_workflow_run(db, repository.id, job_data.run_id, job_data.run_attempt)
    if run is None:
        # workflow_job events can arrive before workflow_run; keep a placeholder
        # row so job details are not lost. A later workflow_run event fills it.
        run = upsert_workflow_run(
            db,
            repository,
            WorkflowRunData(id=job_data.run_id, run_attempt=job_data.run_attempt),
        )
    upsert_workflow_job(db, run, job_data)
    return WebhookStatus.PROCESSED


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
