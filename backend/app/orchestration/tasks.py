"""Celery task definitions.

Tasks are thin wrappers around the service layer:

* ``investigate_run`` executes one idempotent investigation attempt, records
  safe failure state in PostgreSQL and uses Celery retries with exponential
  backoff while ``failure_count < max_attempts``.
* ``purge_expired_logs`` deletes expired log artifacts and metadata in bounded
  batches.
* ``recover_stale_investigations`` requeues interrupted/undelivered jobs and
  re-publishes their tasks.

Task functions are plain module-level callables registered explicitly per
Celery app with ``shared=False``. That keeps multiple app instances (tests,
worker processes) independent and avoids duplicate global task registration.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from celery import Celery

from app.core.config import Settings, get_settings
from app.orchestration.constants import (
    INVESTIGATE_TASK_NAME,
    PURGE_EXPIRED_LOGS_TASK_NAME,
    RECOVER_INVESTIGATIONS_TASK_NAME,
)
from app.orchestration.dispatcher import build_task_dispatcher
from app.orchestration.worker import build_worker_context
from app.services import investigation_jobs, workflow_logs
from app.services.investigation_jobs import (
    execute_investigation_job,
    publish_investigation_tasks,
    recover_stale_investigation_jobs,
)

logger = logging.getLogger(__name__)


class InvestigationTaskRetry(Exception):
    """Safe retry marker carrying only an error code, never exception text."""

    def __init__(self, error_code: str) -> None:
        self.error_code = error_code
        super().__init__(error_code)


def retry_delay_seconds(settings: Settings, retry_index: int) -> int:
    delay = settings.investigation_retry_base_seconds * (2 ** max(retry_index, 0))
    return int(min(delay, settings.investigation_retry_max_seconds))


def investigate_run_task(self: Any, run_id: str, force: bool = False) -> dict[str, str]:
    settings = get_settings()
    try:
        run_uuid = uuid.UUID(run_id)
    except (ValueError, TypeError, AttributeError):
        logger.warning("Investigation task received an invalid run id")
        return {"status": "ignored", "error_code": ""}

    context = build_worker_context(settings)
    result = execute_investigation_job(
        session_factory=context.session_factory,
        storage=context.storage,
        settings=settings,
        run_id=run_uuid,
        force=bool(force),
        task_id=self.request.id,
    )
    if result.should_retry:
        max_retries = max(settings.investigation_max_attempts - 1, 0)
        if self.request.retries < max_retries:
            countdown = retry_delay_seconds(settings, self.request.retries)
            raise self.retry(
                countdown=countdown,
                exc=InvestigationTaskRetry(result.error_code or "investigation_failed"),
                max_retries=max_retries,
            )
        logger.warning(
            "Investigation task retry budget exhausted (run_id=%s); stale recovery will requeue it",
            run_uuid,
        )
    return {"status": result.outcome, "error_code": result.error_code or ""}


def purge_expired_logs_task() -> dict[str, int]:
    settings = get_settings()
    context = build_worker_context(settings)
    deleted_total = 0
    with context.session_factory() as db:
        for _ in range(settings.log_purge_max_batches):
            deleted = workflow_logs.purge_expired_logs(
                db,
                storage=context.storage,
                batch_size=settings.log_purge_batch_size,
            )
            deleted_total += deleted
            if deleted < settings.log_purge_batch_size:
                break
    return {"deleted": deleted_total}


def recover_stale_investigations_task() -> dict[str, int]:
    settings = get_settings()
    context = build_worker_context(settings)
    dispatcher = build_task_dispatcher(settings)
    with context.session_factory() as db:
        plan = recover_stale_investigation_jobs(db, settings=settings)
        db.commit()
        published = 0
        if plan.requeued:
            if dispatcher is None:
                for task in plan.requeued:
                    investigation_jobs.mark_dispatch_failed(
                        db, run_id=task.run_id, task_id=task.task_id
                    )
                db.commit()
            else:
                published = publish_investigation_tasks(db, dispatcher, plan.requeued)
    return {
        "failed": plan.failed,
        "requeued": len(plan.requeued),
        "published": published,
    }


def register_tasks(app: Celery) -> None:
    """Register our task callables on ``app`` exactly once."""
    existing = set(app.tasks)
    if INVESTIGATE_TASK_NAME not in existing:
        app.task(bind=True, name=INVESTIGATE_TASK_NAME, shared=False)(investigate_run_task)
    if PURGE_EXPIRED_LOGS_TASK_NAME not in existing:
        app.task(name=PURGE_EXPIRED_LOGS_TASK_NAME, shared=False)(purge_expired_logs_task)
    if RECOVER_INVESTIGATIONS_TASK_NAME not in existing:
        app.task(name=RECOVER_INVESTIGATIONS_TASK_NAME, shared=False)(
            recover_stale_investigations_task
        )
