"""Durable investigation job lifecycle: enqueue, worker execution, retries, recovery.

PostgreSQL is the source of truth. A job is written to ``investigation_jobs``
first (status ``queued``) and the Celery task is published afterwards. If the
broker is unavailable the row stays queued with ``task_id`` cleared and the
recovery job re-publishes it later. Workers treat duplicate deliveries as
idempotent: completed reports are returned untouched and concurrent duplicate
starts are skipped while the first worker is running.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.exceptions import ConflictError
from app.core.metrics import record_investigation_outcome
from app.models.enums import InvestigationStatus
from app.models.investigation import InvestigationJob, InvestigationReport
from app.models.workflow import WorkflowRun
from app.orchestration.dispatcher import InvestigationTask, TaskDispatcher
from app.repositories.investigations import get_job_for_run
from app.services.audit import record_audit
from app.services.investigations import ENGINE_VERSION, persist_report
from app.storage.logs import LogStorage

logger = logging.getLogger(__name__)

INVESTIGATION_FAILED_CODE = "investigation_failed"
INVESTIGATION_FAILED_MESSAGE = "The investigation could not be completed."
STALE_TIMEOUT_CODE = "stale_timeout"
STALE_TIMEOUT_MESSAGE = "The investigation exceeded the stale timeout and reached the retry limit."
STALE_REQUEUED_CODE = "stale_requeued"
STALE_REQUEUED_MESSAGE = "The investigation was interrupted and has been queued again."
QUEUE_UNAVAILABLE_CODE = "queue_unavailable"
QUEUE_UNAVAILABLE_MESSAGE = (
    "The task broker is unavailable; the investigation will be retried automatically."
)
MAX_RECOVERY_BATCH = 100


@dataclass(frozen=True)
class EnqueueResult:
    job: InvestigationJob
    task: InvestigationTask | None


@dataclass(frozen=True)
class BeginAttemptResult:
    outcome: Literal["started", "existing", "missing", "skipped_running", "not_queued"]
    job_id: uuid.UUID | None = None
    attempt: int = 0


@dataclass(frozen=True)
class FailureResult:
    job_id: uuid.UUID | None
    should_retry: bool
    failure_count: int


@dataclass(frozen=True)
class ExecutionResult:
    outcome: Literal[
        "completed",
        "existing",
        "missing",
        "skipped_running",
        "not_queued",
        "failed",
    ]
    should_retry: bool = False
    error_code: str | None = None


@dataclass(frozen=True)
class RecoveryPlan:
    failed: int
    requeued: tuple[InvestigationTask, ...]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def make_task_id() -> str:
    return uuid.uuid4().hex


def _lock_job(db: Session, run_id: uuid.UUID) -> InvestigationJob | None:
    return db.scalar(
        select(InvestigationJob).where(InvestigationJob.workflow_run_id == run_id).with_for_update()
    )


def _report_engine_version(db: Session, run_id: uuid.UUID) -> str | None:
    return db.scalar(
        select(InvestigationReport.engine_version).where(
            InvestigationReport.workflow_run_id == run_id
        )
    )


def enqueue_investigation(
    db: Session,
    *,
    run: WorkflowRun,
    settings: Settings,
    force: bool = False,
    retry_failed: bool = False,
    now: datetime | None = None,
    task_id_factory: Callable[[], str] = make_task_id,
) -> EnqueueResult:
    """Create or update the durable job row as ``queued``.

    The caller commits before publishing the returned task. Duplicate requests
    are idempotent: queued/running jobs are not queued twice and completed jobs
    are only re-queued with ``force=True`` or ``retry_failed=True`` after a
    failure.
    """
    current = now or _utcnow()
    job = _lock_job(db, run.id)

    if job is None:
        task_id = task_id_factory()
        job = InvestigationJob(
            workflow_run_id=run.id,
            status=InvestigationStatus.QUEUED,
            attempt=0,
            max_attempts=settings.investigation_max_attempts,
            failure_count=0,
            task_id=task_id,
            queued_at=current,
        )
        db.add(job)
        db.flush()
        return EnqueueResult(
            job=job,
            task=InvestigationTask(run_id=run.id, task_id=task_id, force=force),
        )

    if job.status is InvestigationStatus.RUNNING:
        if force:
            raise ConflictError("An investigation is already running for this run.")
        return EnqueueResult(job=job, task=None)

    if job.status in (InvestigationStatus.PENDING, InvestigationStatus.QUEUED):
        if job.task_id is None:
            task_id = task_id_factory()
            job.task_id = task_id
            job.queued_at = current
            job.error_code = None
            job.error_message = None
            db.flush()
            return EnqueueResult(
                job=job,
                task=InvestigationTask(run_id=run.id, task_id=task_id, force=force),
            )
        return EnqueueResult(job=job, task=None)

    if job.status is InvestigationStatus.COMPLETED:
        if not force:
            return EnqueueResult(job=job, task=None)
        task_id = task_id_factory()
        job.status = InvestigationStatus.QUEUED
        job.task_id = task_id
        job.queued_at = current
        job.completed_at = None
        job.error_code = None
        job.error_message = None
        job.failure_count = 0
        db.flush()
        return EnqueueResult(
            job=job,
            task=InvestigationTask(run_id=run.id, task_id=task_id, force=True),
        )

    # FAILED / CANCELLED.
    if not force and not retry_failed:
        return EnqueueResult(job=job, task=None)
    task_id = task_id_factory()
    job.status = InvestigationStatus.QUEUED
    job.task_id = task_id
    job.queued_at = current
    job.completed_at = None
    job.error_code = None
    job.error_message = None
    job.failure_count = 0
    db.flush()
    return EnqueueResult(
        job=job,
        task=InvestigationTask(run_id=run.id, task_id=task_id, force=force),
    )


def mark_dispatch_failed(
    db: Session,
    *,
    run_id: uuid.UUID,
    task_id: str,
    now: datetime | None = None,
) -> bool:
    """Record that publishing a queued task failed; recovery will re-publish it."""
    current = now or _utcnow()
    job = _lock_job(db, run_id)
    if job is None or job.status is not InvestigationStatus.QUEUED or job.task_id != task_id:
        return False
    job.task_id = None
    job.queued_at = current
    job.error_code = QUEUE_UNAVAILABLE_CODE
    job.error_message = QUEUE_UNAVAILABLE_MESSAGE
    db.flush()
    return True


def publish_investigation_tasks(
    db: Session,
    dispatcher: TaskDispatcher,
    tasks: tuple[InvestigationTask, ...] | list[InvestigationTask],
    *,
    now: datetime | None = None,
) -> int:
    """Publish committed tasks; on failure keep the row queued for recovery."""
    published = 0
    for task in tasks:
        try:
            dispatcher.enqueue_investigation(task)
        except Exception:
            logger.warning(
                "Failed to publish investigation task (run_id=%s); leaving queued for recovery",
                task.run_id,
            )
            try:
                if mark_dispatch_failed(db, run_id=task.run_id, task_id=task.task_id, now=now):
                    db.commit()
                else:
                    db.rollback()
            except Exception:
                db.rollback()
                logger.warning("Could not record task publication failure (run_id=%s)", task.run_id)
            continue
        published += 1
    return published


def begin_investigation_attempt(
    db: Session,
    *,
    run_id: uuid.UUID,
    force: bool,
    task_id: str | None,
    now: datetime,
    stale_timeout_seconds: int,
    max_attempts: int,
) -> BeginAttemptResult:
    """Transition a queued job to running, idempotently.

    Duplicate task deliveries are safe: a completed current-engine report is
    returned untouched (even for a forced task redelivery with the same task
    id) and a concurrent duplicate is skipped while the original worker is
    still inside the stale timeout window.
    """
    run = db.get(WorkflowRun, run_id)
    if run is None:
        return BeginAttemptResult(outcome="missing")

    job = _lock_job(db, run_id)
    report_version = _report_engine_version(db, run_id)

    if job is not None and job.status is InvestigationStatus.RUNNING:
        started_at = job.started_at
        if started_at is not None and started_at > now - timedelta(seconds=stale_timeout_seconds):
            return BeginAttemptResult(outcome="skipped_running")

    if report_version == ENGINE_VERSION:
        if job is not None and job.status is InvestigationStatus.COMPLETED:
            # A broker redelivery carries a task_id and must never re-run a
            # completed job, even for a forced request. Only an explicit manual
            # call without a task_id (``force=True, task_id=None``) re-runs.
            if not force or task_id is not None:
                return BeginAttemptResult(
                    outcome="existing", job_id=job.id, attempt=job.attempt or 0
                )
        elif job is None and not force:
            return BeginAttemptResult(outcome="existing")

    if job is None and task_id is not None:
        # Broker tasks must reference a durable job row created by API/webhook
        # enqueueing or recovery. A stray/forged task cannot create job state.
        return BeginAttemptResult(outcome="not_queued")
    if (
        job is not None
        and task_id is not None
        and job.status
        not in (
            InvestigationStatus.PENDING,
            InvestigationStatus.QUEUED,
            InvestigationStatus.RUNNING,
        )
    ):
        return BeginAttemptResult(outcome="not_queued")

    if job is None:
        job = InvestigationJob(
            workflow_run_id=run.id,
            status=InvestigationStatus.RUNNING,
            attempt=0,
            max_attempts=max_attempts,
            failure_count=0,
            started_at=now,
        )
        db.add(job)

    job.status = InvestigationStatus.RUNNING
    job.attempt = (job.attempt or 0) + 1
    job.started_at = now
    job.completed_at = None
    job.error_code = None
    job.error_message = None
    if task_id is not None:
        job.task_id = task_id
    if not job.max_attempts:
        job.max_attempts = max_attempts
    db.flush()
    return BeginAttemptResult(outcome="started", job_id=job.id, attempt=job.attempt)


def complete_investigation_attempt(
    db: Session,
    *,
    run_id: uuid.UUID,
    storage: LogStorage,
    settings: Settings,
    now: datetime,
) -> InvestigationReport:
    run = db.get(WorkflowRun, run_id)
    if run is None:
        raise LookupError("Workflow run no longer exists.")
    job = _lock_job(db, run_id)
    if job is None:
        job = InvestigationJob(
            workflow_run_id=run.id,
            status=InvestigationStatus.RUNNING,
            attempt=1,
            max_attempts=settings.investigation_max_attempts,
            failure_count=0,
            started_at=now,
        )
        db.add(job)
        db.flush()

    report = persist_report(
        db,
        storage=storage,
        settings=settings,
        run=run,
        job=job,
        now=now,
    )
    job.status = InvestigationStatus.COMPLETED
    job.completed_at = now
    job.error_code = None
    job.error_message = None
    job.failure_count = 0
    job.task_id = None
    record_audit(
        db,
        action="investigation.completed",
        organization_id=run.repository.installation.organization_id,
        resource_type="workflow_run",
        resource_id=run.id,
        context={
            "job_id": str(job.id),
            "report_id": str(report.id),
            "engine_version": report.engine_version,
            "primary_category": report.primary_category.value,
        },
    )
    db.flush()
    return report


def record_investigation_failure(
    db: Session,
    *,
    run_id: uuid.UUID,
    error_code: str,
    error_message: str,
    now: datetime | None = None,
) -> FailureResult:
    current = now or _utcnow()
    job = _lock_job(db, run_id)
    if job is None:
        return FailureResult(job_id=None, should_retry=False, failure_count=0)
    if job.status in (
        InvestigationStatus.COMPLETED,
        InvestigationStatus.FAILED,
        InvestigationStatus.CANCELLED,
    ):
        return FailureResult(
            job_id=job.id,
            should_retry=False,
            failure_count=job.failure_count or 0,
        )
    failure_count = (job.failure_count or 0) + 1
    job.failure_count = failure_count
    job.error_code = error_code[:64]
    job.error_message = error_message[:500]
    if failure_count < (job.max_attempts or 1):
        job.status = InvestigationStatus.QUEUED
        job.queued_at = current
        job.completed_at = None
        should_retry = True
    else:
        job.status = InvestigationStatus.FAILED
        job.completed_at = current
        should_retry = False
    run = db.get(WorkflowRun, run_id)
    record_audit(
        db,
        action="investigation.failed",
        organization_id=(run.repository.installation.organization_id if run is not None else None),
        resource_type="workflow_run",
        resource_id=run_id,
        context={
            "job_id": str(job.id),
            "error_code": job.error_code,
            "failure_count": failure_count,
            "retry_scheduled": should_retry,
        },
    )
    db.flush()
    return FailureResult(
        job_id=job.id,
        should_retry=should_retry,
        failure_count=failure_count,
    )


def _safe_record_failure(
    session_factory: sessionmaker[Session],
    *,
    run_id: uuid.UUID,
    now: datetime,
) -> FailureResult | None:
    try:
        with session_factory() as db:
            result = record_investigation_failure(
                db,
                run_id=run_id,
                error_code=INVESTIGATION_FAILED_CODE,
                error_message=INVESTIGATION_FAILED_MESSAGE,
                now=now,
            )
            db.commit()
            return result
    except Exception as exc:
        logger.warning(
            "Investigation failure state could not be recorded (run_id=%s, error=%s)",
            run_id,
            type(exc).__name__,
        )
        return None


def execute_investigation_job(
    *,
    session_factory: sessionmaker[Session],
    storage: LogStorage,
    settings: Settings,
    run_id: uuid.UUID,
    force: bool = False,
    task_id: str | None = None,
    now: datetime | None = None,
) -> ExecutionResult:
    """Run one worker attempt with explicit committed state transitions."""
    current = now or _utcnow()
    try:
        with session_factory() as db:
            begin = begin_investigation_attempt(
                db,
                run_id=run_id,
                force=force,
                task_id=task_id,
                now=current,
                stale_timeout_seconds=settings.investigation_stale_timeout_seconds,
                max_attempts=settings.investigation_max_attempts,
            )
            db.commit()
    except Exception as exc:
        logger.warning(
            "Investigation job could not start (run_id=%s, error=%s)",
            run_id,
            type(exc).__name__,
        )
        failure = _safe_record_failure(session_factory, run_id=run_id, now=now or _utcnow())
        record_investigation_outcome("worker", "failed")
        return ExecutionResult(
            outcome="failed",
            should_retry=failure.should_retry if failure is not None else True,
            error_code=INVESTIGATION_FAILED_CODE,
        )

    if begin.outcome != "started":
        record_investigation_outcome("worker", begin.outcome)
        return ExecutionResult(outcome=begin.outcome)

    try:
        with session_factory() as db:
            complete_investigation_attempt(
                db,
                run_id=run_id,
                storage=storage,
                settings=settings,
                now=now or _utcnow(),
            )
            db.commit()
    except Exception as exc:
        logger.warning(
            "Investigation job attempt failed (run_id=%s, attempt=%s, error=%s)",
            run_id,
            begin.attempt,
            type(exc).__name__,
        )
        failure = _safe_record_failure(session_factory, run_id=run_id, now=now or _utcnow())
        record_investigation_outcome("worker", "failed")
        return ExecutionResult(
            outcome="failed",
            should_retry=failure.should_retry if failure is not None else True,
            error_code=INVESTIGATION_FAILED_CODE,
        )
    record_investigation_outcome("worker", "completed")
    return ExecutionResult(outcome="completed")


def recover_stale_investigation_jobs(
    db: Session,
    *,
    settings: Settings,
    now: datetime | None = None,
    task_id_factory: Callable[[], str] = make_task_id,
) -> RecoveryPlan:
    """Requeue stale running jobs and re-publish stuck queued jobs.

    Running jobs older than ``INVESTIGATION_STALE_TIMEOUT_SECONDS`` count as a
    failed attempt (bounded by ``max_attempts``). Queued jobs older than
    ``INVESTIGATION_REQUEUE_AFTER_SECONDS`` are re-published with a fresh task
    id; duplicate worker deliveries remain safe because processing is
    idempotent.
    """
    current = now or _utcnow()
    stale_cutoff = current - timedelta(seconds=settings.investigation_stale_timeout_seconds)
    requeue_cutoff = current - timedelta(seconds=settings.investigation_requeue_after_seconds)

    failed = 0
    tasks: list[InvestigationTask] = []

    running_jobs = list(
        db.scalars(
            select(InvestigationJob)
            .where(
                InvestigationJob.status == InvestigationStatus.RUNNING,
                InvestigationJob.started_at.is_not(None),
                InvestigationJob.started_at <= stale_cutoff,
            )
            .order_by(InvestigationJob.created_at, InvestigationJob.id)
            .limit(MAX_RECOVERY_BATCH)
            .with_for_update(skip_locked=True)
        ).all()
    )
    for job in running_jobs:
        job.failure_count = (job.failure_count or 0) + 1
        if job.failure_count >= (job.max_attempts or 1):
            job.status = InvestigationStatus.FAILED
            job.completed_at = current
            job.error_code = STALE_TIMEOUT_CODE
            job.error_message = STALE_TIMEOUT_MESSAGE
            failed += 1
        else:
            task_id = task_id_factory()
            job.status = InvestigationStatus.QUEUED
            job.queued_at = current
            job.task_id = task_id
            job.error_code = STALE_REQUEUED_CODE
            job.error_message = STALE_REQUEUED_MESSAGE
            tasks.append(
                InvestigationTask(run_id=job.workflow_run_id, task_id=task_id, force=False)
            )
        record_audit(
            db,
            action="investigation.failed"
            if job.status is InvestigationStatus.FAILED
            else "investigation.requeued",
            organization_id=_run_organization_id(db, job.workflow_run_id),
            resource_type="workflow_run",
            resource_id=job.workflow_run_id,
            context={
                "job_id": str(job.id),
                "reason": "stale_running",
                "failure_count": job.failure_count,
                "error_code": job.error_code,
            },
        )

    queued_jobs = list(
        db.scalars(
            select(InvestigationJob)
            .where(
                InvestigationJob.status == InvestigationStatus.QUEUED,
                or_(
                    InvestigationJob.queued_at.is_(None),
                    InvestigationJob.queued_at <= requeue_cutoff,
                ),
            )
            .order_by(InvestigationJob.created_at, InvestigationJob.id)
            .limit(MAX_RECOVERY_BATCH)
            .with_for_update(skip_locked=True)
        ).all()
    )
    for job in queued_jobs:
        task_id = task_id_factory()
        job.task_id = task_id
        job.queued_at = current
        job.error_code = None
        job.error_message = None
        tasks.append(InvestigationTask(run_id=job.workflow_run_id, task_id=task_id, force=False))
        record_audit(
            db,
            action="investigation.requeued",
            organization_id=_run_organization_id(db, job.workflow_run_id),
            resource_type="workflow_run",
            resource_id=job.workflow_run_id,
            context={"job_id": str(job.id), "reason": "stale_queued"},
        )

    db.flush()
    return RecoveryPlan(failed=failed, requeued=tuple(tasks))


def _run_organization_id(db: Session, run_id: uuid.UUID) -> uuid.UUID | None:
    run = db.get(WorkflowRun, run_id)
    if run is None:
        return None
    return run.repository.installation.organization_id


def get_job_status(db: Session, run_id: uuid.UUID) -> InvestigationJob | None:
    return get_job_for_run(db, run_id)
