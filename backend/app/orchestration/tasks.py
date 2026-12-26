"""Celery task definitions.

Tasks are thin wrappers around the service layer:

* ``investigate_run`` executes one idempotent investigation attempt, records
  safe failure state in PostgreSQL and uses Celery retries with exponential
  backoff while ``failure_count < max_attempts``.
* ``purge_expired_logs`` deletes expired log artifacts and metadata in bounded
  batches.
* ``recover_stale_investigations`` requeues interrupted/undelivered jobs and
  re-publishes their tasks.

Each task binds a request/correlation id (propagated in Celery headers from
the API/webhook request when available, otherwise the Celery task id) so logs
from workers can be correlated with the originating request. Task logs contain
only safe identifiers, outcome enums, counts and durations; exception text and
payloads are never logged.

Task functions are plain module-level callables registered explicitly per
Celery app with ``shared=False``. That keeps multiple app instances (tests,
worker processes) independent and avoids duplicate global task registration.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from celery import Celery

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.metrics import record_logs_purged
from app.core.request_context import bind_request_id, new_request_id, normalise_request_id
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


def _task_request_id(task: Any) -> str:
    """Resolve a safe correlation id from Celery headers or the task id."""
    request = getattr(task, "request", None)
    headers = getattr(request, "headers", None)
    header_value = headers.get("request_id") if isinstance(headers, dict) else None
    task_id = getattr(request, "id", None)
    return (
        normalise_request_id(header_value if isinstance(header_value, str) else None)
        or normalise_request_id(str(task_id) if task_id is not None else None)
        or new_request_id()
    )


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


def investigate_run_task(self: Any, run_id: str, force: bool = False) -> dict[str, str]:
    settings = get_settings()
    with bind_request_id(_task_request_id(self)):
        started = time.perf_counter()
        try:
            run_uuid = uuid.UUID(run_id)
        except (ValueError, TypeError, AttributeError):
            logger.warning(
                "Investigation task received an invalid run id",
                extra={"event": "task.investigation.ignored", "task": "investigate_run"},
            )
            return {"status": "ignored", "error_code": ""}

        log_event(
            logger,
            logging.INFO,
            "task.investigation.started",
            task="investigate_run",
            run_id=str(run_uuid),
            force=bool(force),
        )
        outcome = "failed"
        error_code = ""
        try:
            context = build_worker_context(settings)
            result = execute_investigation_job(
                session_factory=context.session_factory,
                storage=context.storage,
                settings=settings,
                run_id=run_uuid,
                force=bool(force),
                task_id=self.request.id,
            )
            outcome = result.outcome
            error_code = result.error_code or ""
            if result.should_retry:
                max_retries = max(settings.investigation_max_attempts - 1, 0)
                if self.request.retries < max_retries:
                    countdown = retry_delay_seconds(settings, self.request.retries)
                    outcome = "retry_scheduled"
                    log_event(
                        logger,
                        logging.WARNING,
                        "task.investigation.retry_scheduled",
                        task="investigate_run",
                        run_id=str(run_uuid),
                        attempt=int(self.request.retries),
                        countdown_seconds=countdown,
                        error_code=error_code,
                    )
                    raise self.retry(
                        countdown=countdown,
                        exc=InvestigationTaskRetry(result.error_code or "investigation_failed"),
                        max_retries=max_retries,
                    )
                logger.warning(
                    "Investigation task retry budget exhausted (run_id=%s); "
                    "stale recovery will requeue it",
                    run_uuid,
                    extra={
                        "event": "task.investigation.retry_exhausted",
                        "task": "investigate_run",
                        "run_id": str(run_uuid),
                        "error_code": error_code,
                    },
                )
            return {"status": result.outcome, "error_code": result.error_code or ""}
        finally:
            log_event(
                logger,
                logging.INFO,
                "task.investigation.finished",
                task="investigate_run",
                run_id=str(run_uuid),
                outcome=outcome,
                error_code=error_code,
                duration_ms=_elapsed_ms(started),
            )


def purge_expired_logs_task(self: Any = None) -> dict[str, int]:
    settings = get_settings()
    with bind_request_id(_task_request_id(self)):
        started = time.perf_counter()
        deleted_total = 0
        outcome = "failed"
        try:
            context = build_worker_context(settings)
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
            outcome = "completed"
            record_logs_purged(deleted_total)
            return {"deleted": deleted_total}
        finally:
            log_event(
                logger,
                logging.INFO,
                "task.log_purge.finished",
                task="purge_expired_logs",
                outcome=outcome,
                deleted=deleted_total,
                duration_ms=_elapsed_ms(started),
            )


def recover_stale_investigations_task(self: Any = None) -> dict[str, int]:
    settings = get_settings()
    with bind_request_id(_task_request_id(self)):
        started = time.perf_counter()
        failed = 0
        requeued = 0
        published = 0
        outcome = "failed"
        try:
            context = build_worker_context(settings)
            dispatcher = build_task_dispatcher(settings)
            with context.session_factory() as db:
                plan = recover_stale_investigation_jobs(db, settings=settings)
                db.commit()
                failed = plan.failed
                requeued = len(plan.requeued)
                if plan.requeued:
                    if dispatcher is None:
                        for task in plan.requeued:
                            investigation_jobs.mark_dispatch_failed(
                                db, run_id=task.run_id, task_id=task.task_id
                            )
                        db.commit()
                    else:
                        published = publish_investigation_tasks(db, dispatcher, plan.requeued)
            outcome = "completed"
            return {
                "failed": failed,
                "requeued": requeued,
                "published": published,
            }
        finally:
            log_event(
                logger,
                logging.INFO,
                "task.recovery.finished",
                task="recover_stale_investigations",
                outcome=outcome,
                failed=failed,
                requeued=requeued,
                published=published,
                duration_ms=_elapsed_ms(started),
            )


def register_tasks(app: Celery) -> None:
    """Register our task callables on ``app`` exactly once."""
    existing = set(app.tasks)
    if INVESTIGATE_TASK_NAME not in existing:
        app.task(bind=True, name=INVESTIGATE_TASK_NAME, shared=False)(investigate_run_task)
    if PURGE_EXPIRED_LOGS_TASK_NAME not in existing:
        app.task(bind=True, name=PURGE_EXPIRED_LOGS_TASK_NAME, shared=False)(
            purge_expired_logs_task
        )
    if RECOVER_INVESTIGATIONS_TASK_NAME not in existing:
        app.task(bind=True, name=RECOVER_INVESTIGATIONS_TASK_NAME, shared=False)(
            recover_stale_investigations_task
        )
