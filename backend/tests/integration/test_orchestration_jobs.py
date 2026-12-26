"""Integration tests for durable investigation jobs, recovery and worker tasks."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.exceptions import ConflictError
from app.core.metrics import METRICS
from app.models import (
    AuditLog,
    InvestigationJob,
    InvestigationReport,
    InvestigationStatus,
    WorkflowLog,
    WorkflowRun,
)
from app.orchestration import tasks as tasks_module
from app.orchestration.dispatcher import InvestigationTask
from app.orchestration.worker import WorkerContext
from app.services.investigation_jobs import (
    INVESTIGATION_FAILED_CODE,
    INVESTIGATION_FAILED_MESSAGE,
    QUEUE_UNAVAILABLE_CODE,
    STALE_REQUEUED_CODE,
    STALE_TIMEOUT_CODE,
    STALE_TIMEOUT_MESSAGE,
    begin_investigation_attempt,
    enqueue_investigation,
    execute_investigation_job,
    mark_dispatch_failed,
    publish_investigation_tasks,
    recover_stale_investigation_jobs,
)
from app.storage.logs import build_log_storage
from tests.factories import (
    make_installation,
    make_organization,
    make_repository,
    make_user,
    make_workflow_job,
    make_workflow_run,
)
from tests.fakes import FakeTaskDispatcher


@dataclass
class JobWorld:
    run_id: uuid.UUID
    run_job_id: uuid.UUID
    repository_id: uuid.UUID


@pytest.fixture
def settings(api_settings: Settings) -> Settings:
    return api_settings.model_copy(
        update={
            "orchestration_backend": "celery",
            "redis_url": SecretStr("redis://localhost:6379/0"),
            "investigation_max_attempts": 2,
            "investigation_retry_base_seconds": 5,
            "investigation_retry_max_seconds": 20,
            "investigation_task_soft_time_limit_seconds": 30,
            "investigation_task_time_limit_seconds": 60,
            "investigation_requeue_after_seconds": 60,
            "investigation_stale_timeout_seconds": 120,
            "investigation_recovery_interval_seconds": 30,
            "log_purge_batch_size": 10,
            "log_purge_max_batches": 3,
        }
    )


@pytest.fixture
def world(db_factory: sessionmaker[Session]) -> JobWorld:
    with db_factory() as db:
        user = make_user(db, "owner")
        org = make_organization(db, user)
        installation = make_installation(db, org)
        repository = make_repository(db, installation)
        run = make_workflow_run(db, repository)
        job = make_workflow_job(db, run)
        db.commit()
        return JobWorld(run_id=run.id, run_job_id=job.id, repository_id=repository.id)


def _get_run(db: Session, world: JobWorld) -> WorkflowRun:
    run = db.get(WorkflowRun, world.run_id)
    assert run is not None
    return run


def _get_job(db: Session, run_id: uuid.UUID) -> InvestigationJob | None:
    return db.scalar(select(InvestigationJob).where(InvestigationJob.workflow_run_id == run_id))


def test_enqueue_creates_queued_job_and_duplicate_request_is_idempotent(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    t0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    with db_factory() as db:
        result = enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            now=t0,
            task_id_factory=lambda: "task-a",
        )
        db.commit()

    assert result.task == InvestigationTask(run_id=world.run_id, task_id="task-a", force=False)
    assert result.job.status is InvestigationStatus.QUEUED
    assert result.job.attempt == 0
    assert result.job.max_attempts == 2
    assert result.job.failure_count == 0
    assert result.job.task_id == "task-a"
    assert result.job.queued_at == t0
    assert result.job.started_at is None
    assert result.job.completed_at is None
    assert result.job.error_code is None

    with db_factory() as db:
        duplicate = enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            now=t0 + timedelta(seconds=5),
            task_id_factory=lambda: "task-b",
        )
        db.commit()
        assert duplicate.task is None
        assert duplicate.job.task_id == "task-a"
        assert db.scalar(select(func.count()).select_from(InvestigationJob)) == 1


def test_enqueue_force_retry_failed_and_running_conflict(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    t0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    with db_factory() as db:
        db.add(
            InvestigationJob(
                workflow_run_id=world.run_id,
                status=InvestigationStatus.COMPLETED,
                attempt=1,
                max_attempts=2,
                failure_count=0,
                completed_at=t0,
            )
        )
        db.commit()

    with db_factory() as db:
        unchanged = enqueue_investigation(db, run=_get_run(db, world), settings=settings, now=t0)
        assert unchanged.task is None
        assert unchanged.job.status is InvestigationStatus.COMPLETED

        forced = enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            force=True,
            now=t0 + timedelta(seconds=1),
            task_id_factory=lambda: "task-force",
        )
        db.commit()
        assert forced.task is not None
        assert forced.task.force is True
        assert forced.task.task_id == "task-force"
        assert forced.job.status is InvestigationStatus.QUEUED
        assert forced.job.task_id == "task-force"
        assert forced.job.queued_at == t0 + timedelta(seconds=1)
        assert forced.job.completed_at is None
        assert forced.job.failure_count == 0

    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        job.status = InvestigationStatus.RUNNING
        job.started_at = t0 + timedelta(seconds=2)
        db.commit()

    with db_factory() as db:
        with pytest.raises(ConflictError):
            enqueue_investigation(
                db,
                run=_get_run(db, world),
                settings=settings,
                force=True,
            )
        db.rollback()
        skipped = enqueue_investigation(db, run=_get_run(db, world), settings=settings)
        assert skipped.task is None
        assert skipped.job.status is InvestigationStatus.RUNNING

    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        job.status = InvestigationStatus.FAILED
        job.completed_at = t0 + timedelta(seconds=3)
        job.error_code = "investigation_failed"
        job.error_message = INVESTIGATION_FAILED_MESSAGE
        job.failure_count = 2
        db.commit()

    with db_factory() as db:
        not_retried = enqueue_investigation(
            db, run=_get_run(db, world), settings=settings, now=t0 + timedelta(seconds=4)
        )
        assert not_retried.task is None
        assert not_retried.job.status is InvestigationStatus.FAILED

        retried = enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            retry_failed=True,
            now=t0 + timedelta(seconds=5),
            task_id_factory=lambda: "task-retry",
        )
        db.commit()
        assert retried.task is not None
        assert retried.task.force is False
        assert retried.job.status is InvestigationStatus.QUEUED
        assert retried.job.task_id == "task-retry"
        assert retried.job.completed_at is None
        assert retried.job.error_code is None
        assert retried.job.error_message is None
        assert retried.job.failure_count == 0


def test_publish_failure_leaves_job_for_recovery_and_does_not_leak_error(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    t0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    with db_factory() as db:
        result = enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            now=t0,
            task_id_factory=lambda: "task-a",
        )
        db.commit()
        assert result.task is not None
        task = result.task

    dispatcher = FakeTaskDispatcher(failures=1)
    with db_factory() as db:
        published = publish_investigation_tasks(
            db, dispatcher, (task,), now=t0 + timedelta(seconds=2)
        )
        assert published == 0
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.QUEUED
        assert job.task_id is None
        assert job.error_code == QUEUE_UNAVAILABLE_CODE
        assert "secret-broker-detail" not in (job.error_message or "")
        assert job.queued_at == t0 + timedelta(seconds=2)

    with db_factory() as db:
        assert (
            mark_dispatch_failed(db, run_id=world.run_id, task_id="different-task", now=t0) is False
        )
        db.rollback()

    t2 = t0 + timedelta(seconds=70)
    with db_factory() as db:
        plan = recover_stale_investigation_jobs(
            db,
            settings=settings,
            now=t2,
            task_id_factory=lambda: "task-b",
        )
        db.commit()
        assert plan.failed == 0
        assert len(plan.requeued) == 1
        recovered_task = plan.requeued[0]
        assert recovered_task == InvestigationTask(
            run_id=world.run_id, task_id="task-b", force=False
        )
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.QUEUED
        assert job.task_id == "task-b"
        assert job.queued_at == t2
        assert job.error_code is None
        assert job.error_message is None

    with db_factory() as db:
        published = publish_investigation_tasks(db, dispatcher, (recovered_task,))
        assert published == 1
    assert dispatcher.tasks == [recovered_task]


def test_execute_job_completes_and_duplicate_deliveries_are_idempotent(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    storage = build_log_storage(settings)
    t0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    with db_factory() as db:
        result = enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            now=t0,
            task_id_factory=lambda: "task-1",
        )
        db.commit()
        assert result.task is not None

    first = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        force=False,
        task_id="task-1",
        now=t0 + timedelta(seconds=10),
    )
    assert first.outcome == "completed"
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.COMPLETED
        assert job.attempt == 1
        assert job.failure_count == 0
        assert job.task_id is None
        assert job.error_code is None
        assert job.error_message is None
        assert job.completed_at == t0 + timedelta(seconds=10)
        report = db.scalar(
            select(InvestigationReport).where(InvestigationReport.workflow_run_id == world.run_id)
        )
        assert report is not None
        assert report.engine_version == "1"
        assert report.classifications[0].rule_id == "failure.unknown.no_logs.v1"

    for force in (False, True):
        duplicate = execute_investigation_job(
            session_factory=db_factory,
            storage=storage,
            settings=settings,
            run_id=world.run_id,
            force=force,
            task_id="task-1",
            now=t0 + timedelta(seconds=20),
        )
        assert duplicate.outcome == "existing"
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.attempt == 1

    with db_factory() as db:
        forced = enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            force=True,
            now=t0 + timedelta(seconds=30),
            task_id_factory=lambda: "task-2",
        )
        db.commit()
        assert forced.task is not None and forced.task.force is True

    rerun = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        force=True,
        task_id="task-2",
        now=t0 + timedelta(seconds=40),
    )
    assert rerun.outcome == "completed"
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.attempt == 2
        assert job.status is InvestigationStatus.COMPLETED

    duplicate_forced = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        force=True,
        task_id="task-2",
        now=t0 + timedelta(seconds=50),
    )
    assert duplicate_forced.outcome == "existing"

    manual_force = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        force=True,
        task_id=None,
        now=t0 + timedelta(seconds=60),
    )
    assert manual_force.outcome == "completed"
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.attempt == 3
        assert db.scalar(select(func.count()).select_from(InvestigationReport)) == 1


def test_execute_job_handles_missing_run_and_skips_concurrent_worker(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    storage = build_log_storage(settings)
    missing = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=uuid.uuid4(),
        task_id="task-missing",
    )
    assert missing.outcome == "missing"

    now = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    with db_factory() as db:
        db.add(
            InvestigationJob(
                workflow_run_id=world.run_id,
                status=InvestigationStatus.RUNNING,
                attempt=1,
                max_attempts=2,
                failure_count=0,
                task_id="original-task",
                started_at=now - timedelta(seconds=10),
            )
        )
        db.commit()

    skipped = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        task_id="duplicate-task",
        now=now,
    )
    assert skipped.outcome == "skipped_running"
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.RUNNING
        assert job.attempt == 1
        assert job.task_id == "original-task"
        assert db.scalar(select(InvestigationReport)) is None


def test_task_without_queued_job_is_ignored_without_creating_state(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    storage = build_log_storage(settings)
    result = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        task_id="forged-task",
        force=False,
    )
    assert result.outcome == "not_queued"
    with db_factory() as db:
        assert _get_job(db, world.run_id) is None
        assert db.scalar(select(InvestigationReport)) is None

    with db_factory() as db:
        db.add(
            InvestigationJob(
                workflow_run_id=world.run_id,
                status=InvestigationStatus.FAILED,
                attempt=2,
                max_attempts=2,
                failure_count=2,
                error_code=INVESTIGATION_FAILED_CODE,
                completed_at=datetime(2026, 12, 23, 10, 0, tzinfo=UTC),
            )
        )
        db.commit()

    stale = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        task_id="late-task",
        force=False,
    )
    assert stale.outcome == "not_queued"
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.FAILED
        assert job.attempt == 2
        assert db.scalar(select(InvestigationReport)) is None


def test_failed_attempts_retry_then_mark_failed_without_leaking_exception_text(
    db_factory: sessionmaker[Session],
    world: JobWorld,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = build_log_storage(settings)
    t0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    with db_factory() as db:
        enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            now=t0,
            task_id_factory=lambda: "task-1",
        )
        db.commit()

    def fail_persist(*_args: object, **_kwargs: object) -> InvestigationReport:
        raise RuntimeError("sensitive-detail-in-exception")

    monkeypatch.setattr("app.services.investigation_jobs.persist_report", fail_persist)

    first = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        task_id="task-1",
        now=t0 + timedelta(seconds=1),
    )
    assert first.outcome == "failed"
    assert first.should_retry is True
    assert first.error_code == INVESTIGATION_FAILED_CODE
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.QUEUED
        assert job.attempt == 1
        assert job.failure_count == 1
        assert job.error_code == INVESTIGATION_FAILED_CODE
        assert job.error_message == INVESTIGATION_FAILED_MESSAGE
        assert "sensitive-detail-in-exception" not in (job.error_message or "")
        assert job.completed_at is None
        assert db.scalar(select(InvestigationReport)) is None

    second = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        task_id="task-1",
        now=t0 + timedelta(seconds=5),
    )
    assert second.outcome == "failed"
    assert second.should_retry is False
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.FAILED
        assert job.attempt == 2
        assert job.failure_count == 2
        assert job.error_code == INVESTIGATION_FAILED_CODE
        assert job.error_message == INVESTIGATION_FAILED_MESSAGE
        assert job.completed_at == t0 + timedelta(seconds=5)
        assert "sensitive-detail" not in (job.error_message or "")
        assert db.scalar(select(InvestigationReport)) is None


def test_stale_recovery_bounds_running_jobs_and_requeues_stuck_queued_jobs(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    t0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    now = t0 + timedelta(seconds=200)

    with db_factory() as db:
        base_run = db.get(WorkflowRun, world.run_id)
        assert base_run is not None
        repo = base_run.repository
        runs = [world.run_id]
        for _ in range(5):
            extra = make_workflow_run(db, repo)
            runs.append(extra.id)
        jobs = {
            "stale_running_retry": InvestigationJob(
                workflow_run_id=runs[0],
                status=InvestigationStatus.RUNNING,
                attempt=1,
                max_attempts=2,
                failure_count=0,
                started_at=t0,
                task_id="old-run-1",
            ),
            "stale_running_failed": InvestigationJob(
                workflow_run_id=runs[1],
                status=InvestigationStatus.RUNNING,
                attempt=2,
                max_attempts=2,
                failure_count=1,
                started_at=t0,
                task_id="old-run-2",
            ),
            "fresh_running": InvestigationJob(
                workflow_run_id=runs[2],
                status=InvestigationStatus.RUNNING,
                attempt=1,
                max_attempts=2,
                failure_count=0,
                started_at=t0 + timedelta(seconds=150),
                task_id="fresh-run",
            ),
            "stale_queued": InvestigationJob(
                workflow_run_id=runs[3],
                status=InvestigationStatus.QUEUED,
                attempt=0,
                max_attempts=2,
                failure_count=0,
                queued_at=t0,
                task_id="old-queued",
                error_code=QUEUE_UNAVAILABLE_CODE,
                error_message="temporary",
            ),
            "fresh_queued": InvestigationJob(
                workflow_run_id=runs[4],
                status=InvestigationStatus.QUEUED,
                attempt=0,
                max_attempts=2,
                failure_count=0,
                queued_at=t0 + timedelta(seconds=150),
                task_id="fresh-queued",
            ),
            "completed": InvestigationJob(
                workflow_run_id=runs[5],
                status=InvestigationStatus.COMPLETED,
                attempt=1,
                max_attempts=2,
                failure_count=0,
                queued_at=t0,
                completed_at=t0,
            ),
        }
        db.add_all(jobs.values())
        db.commit()

    counter = iter(["new-task-1", "new-task-2"])

    with db_factory() as db:
        plan = recover_stale_investigation_jobs(
            db, settings=settings, now=now, task_id_factory=lambda: next(counter)
        )
        db.commit()

        assert plan.failed == 1
        by_run = {task.run_id: task for task in plan.requeued}
        assert set(by_run) == {runs[0], runs[3]}
        assert by_run[runs[0]].task_id == "new-task-1"
        assert by_run[runs[3]].task_id == "new-task-2"
        assert all(task.force is False for task in plan.requeued)

        retry_job = _get_job(db, runs[0])
        assert retry_job is not None
        assert retry_job.status is InvestigationStatus.QUEUED
        assert retry_job.failure_count == 1
        assert retry_job.task_id == "new-task-1"
        assert retry_job.queued_at == now
        assert retry_job.error_code == STALE_REQUEUED_CODE
        assert retry_job.completed_at is None

        failed_job = _get_job(db, runs[1])
        assert failed_job is not None
        assert failed_job.status is InvestigationStatus.FAILED
        assert failed_job.failure_count == 2
        assert failed_job.error_code == STALE_TIMEOUT_CODE
        assert failed_job.error_message == STALE_TIMEOUT_MESSAGE
        assert failed_job.completed_at == now

        fresh_running = _get_job(db, runs[2])
        assert fresh_running is not None
        assert fresh_running.status is InvestigationStatus.RUNNING
        assert fresh_running.task_id == "fresh-run"

        requeued = _get_job(db, runs[3])
        assert requeued is not None
        assert requeued.status is InvestigationStatus.QUEUED
        assert requeued.task_id == "new-task-2"
        assert requeued.queued_at == now
        assert requeued.error_code is None
        assert requeued.error_message is None

        fresh_queued = _get_job(db, runs[4])
        assert fresh_queued is not None
        assert fresh_queued.task_id == "fresh-queued"

        completed = _get_job(db, runs[5])
        assert completed is not None
        assert completed.status is InvestigationStatus.COMPLETED


def test_begin_attempt_requires_stale_running_window(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    t0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    with db_factory() as db:
        db.add(
            InvestigationJob(
                workflow_run_id=world.run_id,
                status=InvestigationStatus.RUNNING,
                attempt=1,
                max_attempts=2,
                failure_count=0,
                started_at=t0,
                task_id="stale-task",
            )
        )
        db.commit()

    with db_factory() as db:
        result = begin_investigation_attempt(
            db,
            run_id=world.run_id,
            force=False,
            task_id="replacement-task",
            now=t0 + timedelta(seconds=121),
            stale_timeout_seconds=settings.investigation_stale_timeout_seconds,
            max_attempts=2,
        )
        db.commit()
        assert result.outcome == "started"
        assert result.attempt == 2
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.RUNNING
        assert job.task_id == "replacement-task"
        assert job.attempt == 2


def test_mark_dispatch_failed_only_applies_to_matching_queued_job(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    t0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    with db_factory() as db:
        enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            now=t0,
            task_id_factory=lambda: "task-a",
        )
        db.commit()
    with db_factory() as db:
        assert mark_dispatch_failed(db, run_id=uuid.uuid4(), task_id="task-a", now=t0) is False
        assert mark_dispatch_failed(db, run_id=world.run_id, task_id="other", now=t0) is False
        db.rollback()
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        job.status = InvestigationStatus.COMPLETED
        db.commit()
    with db_factory() as db:
        assert mark_dispatch_failed(db, run_id=world.run_id, task_id="task-a", now=t0) is False


def test_purge_expired_logs_task_deletes_expired_artifact_and_row(
    db_factory: sessionmaker[Session],
    world: JobWorld,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(UTC)
    storage = build_log_storage(settings)
    with db_factory() as db:
        run = _get_run(db, world)
        repo = run.repository
        fresh_job = make_workflow_job(db, run)
        expired_key = f"repos/{world.repository_id}/jobs/{world.run_job_id}.log"
        fresh_key = f"repos/{world.repository_id}/jobs/{fresh_job.id}.log"
        db.add(
            WorkflowLog(
                workflow_job_id=world.run_job_id,
                storage_key=expired_key,
                size_bytes=4,
                expires_at=now - timedelta(days=1),
                content_type="text/plain",
            )
        )
        db.add(
            WorkflowLog(
                workflow_job_id=fresh_job.id,
                storage_key=fresh_key,
                size_bytes=4,
                expires_at=now + timedelta(days=1),
                content_type="text/plain",
            )
        )
        db.commit()
        assert repo is not None

    storage.save(expired_key, b"log\n")
    storage.save(fresh_key, b"log\n")
    context = WorkerContext(settings=settings, session_factory=db_factory, storage=storage)
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)
    monkeypatch.setattr(tasks_module, "build_worker_context", lambda _settings: context)

    result = tasks_module.purge_expired_logs_task()

    assert result == {"deleted": 1}
    with db_factory() as db:
        remaining = list(db.scalars(select(WorkflowLog)).all())
        assert [row.storage_key for row in remaining] == [fresh_key]
    assert not (Path(settings.log_storage_local_root) / expired_key).exists()
    assert (Path(settings.log_storage_local_root) / fresh_key).exists()


def test_recover_task_requeues_and_publishes_stale_queued_job(
    db_factory: sessionmaker[Session],
    world: JobWorld,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale_time = datetime.now(UTC) - timedelta(days=1)
    storage = build_log_storage(settings)
    with db_factory() as db:
        enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            now=stale_time,
            task_id_factory=lambda: "old-task",
        )
        db.commit()

    dispatcher = FakeTaskDispatcher()
    context = WorkerContext(settings=settings, session_factory=db_factory, storage=storage)
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)
    monkeypatch.setattr(tasks_module, "build_worker_context", lambda _settings: context)
    monkeypatch.setattr(tasks_module, "build_task_dispatcher", lambda _settings: dispatcher)

    result = tasks_module.recover_stale_investigations_task()

    assert result == {"failed": 0, "requeued": 1, "published": 1}
    assert len(dispatcher.tasks) == 1
    published = dispatcher.tasks[0]
    assert published.run_id == world.run_id
    assert published.task_id != "old-task"
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.QUEUED
        assert job.task_id == published.task_id
        assert job.error_code is None


def test_recover_task_records_queue_unavailable_when_no_dispatcher(
    db_factory: sessionmaker[Session],
    world: JobWorld,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale_time = datetime.now(UTC) - timedelta(days=1)
    storage = build_log_storage(settings)
    with db_factory() as db:
        enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            now=stale_time,
            task_id_factory=lambda: "old-task",
        )
        db.commit()

    context = WorkerContext(settings=settings, session_factory=db_factory, storage=storage)
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)
    monkeypatch.setattr(tasks_module, "build_worker_context", lambda _settings: context)
    monkeypatch.setattr(tasks_module, "build_task_dispatcher", lambda _settings: None)

    result = tasks_module.recover_stale_investigations_task()

    assert result == {"failed": 0, "requeued": 1, "published": 0}
    with db_factory() as db:
        job = _get_job(db, world.run_id)
        assert job is not None
        assert job.status is InvestigationStatus.QUEUED
        assert job.task_id is None
        assert job.error_code == QUEUE_UNAVAILABLE_CODE


def test_worker_completion_records_system_audit_event(
    db_factory: sessionmaker[Session], world: JobWorld, settings: Settings
) -> None:
    storage = build_log_storage(settings)
    t0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    with db_factory() as db:
        enqueue_investigation(
            db,
            run=_get_run(db, world),
            settings=settings,
            now=t0,
            task_id_factory=lambda: "task-audit",
        )
        db.commit()

    METRICS.reset()
    result = execute_investigation_job(
        session_factory=db_factory,
        storage=storage,
        settings=settings,
        run_id=world.run_id,
        force=False,
        task_id="task-audit",
        now=t0 + timedelta(seconds=10),
    )
    assert result.outcome == "completed"
    assert (
        'cifi_investigation_outcomes_total{mode="worker",outcome="completed"} 1' in METRICS.render()
    )
    METRICS.reset()

    with db_factory() as db:
        run = _get_run(db, world)
        expected_org_id = run.repository.installation.organization_id
        row = db.scalar(select(AuditLog).where(AuditLog.action == "investigation.completed"))
        assert row is not None
        assert row.organization_id == expected_org_id
        assert row.actor_user_id is None
        assert row.resource_type == "workflow_run"
        assert row.resource_id == str(world.run_id)
        assert row.context is not None
        assert row.context["job_id"]
        assert row.context["report_id"]
        assert row.context["engine_version"]
