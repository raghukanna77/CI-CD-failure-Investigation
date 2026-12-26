"""Unit tests for Celery app configuration, dispatcher and task wrappers."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.request_context import (
    bind_request_id,
    get_request_id,
    normalise_request_id,
)
from app.orchestration import tasks as tasks_module
from app.orchestration.celery_app import create_celery_app
from app.orchestration.constants import (
    INVESTIGATE_TASK_NAME,
    PURGE_EXPIRED_LOGS_TASK_NAME,
    RECOVER_INVESTIGATIONS_TASK_NAME,
)
from app.orchestration.dispatcher import (
    CeleryTaskDispatcher,
    InvestigationTask,
    build_task_dispatcher,
)
from app.orchestration.worker import WorkerContext, _cached_engine, build_worker_context
from app.services.investigation_jobs import ExecutionResult, RecoveryPlan
from app.storage.logs import LocalLogStorage

VALID_URL = "postgresql+psycopg://cifi:local-test-password@localhost:5432/cifi"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test",
        "database_url": VALID_URL,
        "redis_url": "redis://localhost:6379/0",
        "orchestration_backend": "celery",
        "investigation_max_attempts": 3,
        "investigation_retry_base_seconds": 15,
        "investigation_retry_max_seconds": 300,
        "investigation_task_soft_time_limit_seconds": 120,
        "investigation_task_time_limit_seconds": 180,
        "investigation_requeue_after_seconds": 600,
        "investigation_stale_timeout_seconds": 900,
        "investigation_recovery_interval_seconds": 120,
        "log_purge_interval_minutes": 60,
        "log_purge_batch_size": 100,
        "log_purge_max_batches": 10,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def test_celery_app_configuration_and_task_registration() -> None:
    settings = _settings(celery_task_queue="custom-investigations")
    app = create_celery_app(settings)

    assert app.conf.broker_url == "redis://localhost:6379/0"
    assert app.conf.result_backend is None
    assert app.conf.task_ignore_result is True
    assert app.conf.task_store_eager_result is False
    assert app.conf.task_serializer == "json"
    assert app.conf.result_serializer == "json"
    assert app.conf.accept_content == ["json"]
    assert app.conf.timezone == "UTC"
    assert app.conf.enable_utc is True
    assert app.conf.task_acks_late is True
    assert app.conf.task_reject_on_worker_lost is True
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.task_always_eager is False
    assert app.conf.task_default_queue == "custom-investigations"
    assert app.conf.task_routes == {
        INVESTIGATE_TASK_NAME: {"queue": "custom-investigations"},
        PURGE_EXPIRED_LOGS_TASK_NAME: {"queue": "custom-investigations"},
        RECOVER_INVESTIGATIONS_TASK_NAME: {"queue": "custom-investigations"},
    }
    assert app.conf.task_soft_time_limit == 120
    assert app.conf.task_time_limit == 180
    assert set(app.conf.beat_schedule) == {
        "purge-expired-logs",
        "recover-stale-investigations",
    }
    assert app.conf.beat_schedule["purge-expired-logs"] == {
        "task": PURGE_EXPIRED_LOGS_TASK_NAME,
        "schedule": 3600.0,
    }
    assert app.conf.beat_schedule["recover-stale-investigations"] == {
        "task": RECOVER_INVESTIGATIONS_TASK_NAME,
        "schedule": 120.0,
    }
    assert {
        INVESTIGATE_TASK_NAME,
        PURGE_EXPIRED_LOGS_TASK_NAME,
        RECOVER_INVESTIGATIONS_TASK_NAME,
    } <= set(app.tasks)


def test_celery_app_can_be_created_twice_without_global_task_duplicates() -> None:
    settings = _settings()
    first = create_celery_app(settings)
    second = create_celery_app(settings)

    for name in (
        INVESTIGATE_TASK_NAME,
        PURGE_EXPIRED_LOGS_TASK_NAME,
        RECOVER_INVESTIGATIONS_TASK_NAME,
    ):
        assert first.tasks[name] is not second.tasks[name]
        assert first.tasks[name].app is first
        assert second.tasks[name].app is second


def test_inline_settings_create_memory_app_without_redis() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=VALID_URL,
        orchestration_backend="inline",
        redis_url=None,
    )
    app = create_celery_app(settings)

    assert app.conf.broker_url == "memory://"
    assert app.conf.task_always_eager is False
    assert app.conf.result_backend is None


def test_create_celery_app_rejects_missing_broker_when_not_eager() -> None:
    settings = _settings().model_copy(update={"celery_task_always_eager": False, "redis_url": None})

    with pytest.raises(ValueError, match="REDIS_URL"):
        create_celery_app(settings)


def test_build_task_dispatcher_reflects_orchestration_backend() -> None:
    inline = Settings(
        _env_file=None,
        environment="test",
        database_url=VALID_URL,
        orchestration_backend="inline",
        redis_url=None,
    )
    assert build_task_dispatcher(inline) is None

    dispatcher = build_task_dispatcher(_settings())
    assert isinstance(dispatcher, CeleryTaskDispatcher)


def test_celery_dispatcher_propagates_request_id_in_task_headers() -> None:
    captured: dict[str, object] = {}

    class FakeRegisteredTask:
        def apply_async(self, **kwargs: object) -> None:
            captured.update(kwargs)

    fake_app = SimpleNamespace(tasks={INVESTIGATE_TASK_NAME: FakeRegisteredTask()})
    dispatcher = CeleryTaskDispatcher(fake_app, queue="investigations")  # type: ignore[arg-type]
    run_id = uuid.uuid4()

    with bind_request_id("req-from-api"):
        dispatcher.enqueue_investigation(
            InvestigationTask(run_id=run_id, task_id="task-headers", force=True)
        )

    assert captured["args"] == [str(run_id), True]
    assert captured["task_id"] == "task-headers"
    assert captured["queue"] == "investigations"
    assert captured["headers"] == {"request_id": "req-from-api"}

    dispatcher.enqueue_investigation(
        InvestigationTask(run_id=run_id, task_id="task-generated", force=False)
    )
    generated_headers = captured["headers"]
    assert isinstance(generated_headers, dict)
    assert normalise_request_id(generated_headers["request_id"]) is not None


def test_celery_dispatcher_runs_registered_task_eagerly_with_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(celery_task_always_eager=True)
    app = create_celery_app(settings)
    captured: dict[str, object] = {}

    def fake_execute(**kwargs: object) -> ExecutionResult:
        captured.update(kwargs)
        return ExecutionResult(outcome="completed")

    context = SimpleNamespace(session_factory=object(), storage=object())
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)
    monkeypatch.setattr(tasks_module, "build_worker_context", lambda _settings: context)
    monkeypatch.setattr(tasks_module, "execute_investigation_job", fake_execute)

    run_id = uuid.uuid4()
    dispatcher = CeleryTaskDispatcher(app, queue=settings.celery_task_queue)
    dispatcher.enqueue_investigation(
        InvestigationTask(run_id=run_id, task_id="task-xyz", force=True)
    )

    assert captured == {
        "session_factory": context.session_factory,
        "storage": context.storage,
        "settings": settings,
        "run_id": run_id,
        "force": True,
        "task_id": "task-xyz",
    }


class _RetryCalled(Exception):
    pass


class _FakeTask:
    def __init__(self, retries: int = 0) -> None:
        self.request = SimpleNamespace(id="task-1", retries=retries)
        self.retry_calls: list[dict[str, object]] = []

    def retry(self, **kwargs: object) -> None:
        self.retry_calls.append(kwargs)
        raise _RetryCalled()


def _stub_context(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)
    monkeypatch.setattr(
        tasks_module,
        "build_worker_context",
        lambda _settings: SimpleNamespace(session_factory=object(), storage=object()),
    )


def test_invalid_run_id_is_ignored_without_building_worker_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings()
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)

    def fail_context(_settings: Settings) -> WorkerContext:
        raise AssertionError("context must not be built for an invalid id")

    monkeypatch.setattr(tasks_module, "build_worker_context", fail_context)

    result = tasks_module.investigate_run_task(_FakeTask(), "not-a-uuid", False)  # type: ignore[arg-type]

    assert result == {"status": "ignored", "error_code": ""}


def test_investigate_task_retries_with_bounded_exponential_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(
        investigation_max_attempts=3,
        investigation_retry_base_seconds=15,
        investigation_retry_max_seconds=20,
    )
    _stub_context(monkeypatch, settings)
    captured: list[dict[str, object]] = []

    def fake_execute(**kwargs: object) -> ExecutionResult:
        captured.append(kwargs)
        return ExecutionResult(
            outcome="failed", should_retry=True, error_code="investigation_failed"
        )

    monkeypatch.setattr(tasks_module, "execute_investigation_job", fake_execute)
    run_id = uuid.uuid4()

    first = _FakeTask(retries=0)
    with pytest.raises(_RetryCalled):
        tasks_module.investigate_run_task(first, str(run_id), True)  # type: ignore[arg-type]
    assert first.retry_calls[0]["countdown"] == 15
    assert first.retry_calls[0]["max_retries"] == 2
    retry_exc = first.retry_calls[0]["exc"]
    assert isinstance(retry_exc, tasks_module.InvestigationTaskRetry)
    assert retry_exc.error_code == "investigation_failed"
    assert captured[0]["run_id"] == run_id
    assert captured[0]["force"] is True
    assert captured[0]["task_id"] == "task-1"

    second = _FakeTask(retries=1)
    with pytest.raises(_RetryCalled):
        tasks_module.investigate_run_task(second, str(run_id), False)  # type: ignore[arg-type]
    assert second.retry_calls[0]["countdown"] == 20  # capped at retry max

    exhausted = _FakeTask(retries=2)
    result = tasks_module.investigate_run_task(exhausted, str(run_id), False)  # type: ignore[arg-type]
    assert result == {"status": "failed", "error_code": "investigation_failed"}
    assert exhausted.retry_calls == []


def test_investigate_task_binds_propagated_request_id_and_logs_outcome(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    settings = _settings()
    _stub_context(monkeypatch, settings)
    observed: list[str | None] = []

    def fake_execute(**_kwargs: object) -> ExecutionResult:
        observed.append(get_request_id())
        return ExecutionResult(outcome="completed")

    monkeypatch.setattr(tasks_module, "execute_investigation_job", fake_execute)
    task = _FakeTask()
    task.request = SimpleNamespace(
        id="task-1",
        retries=0,
        headers={"request_id": "req-propagated"},
    )
    run_id = str(uuid.uuid4())

    with caplog.at_level(logging.INFO, logger="app.orchestration.tasks"):
        result = tasks_module.investigate_run_task(task, run_id, False)  # type: ignore[arg-type]

    assert result == {"status": "completed", "error_code": ""}
    assert observed == ["req-propagated"]
    assert get_request_id() is None
    finished = [
        record
        for record in caplog.records
        if getattr(record, "event", None) == "task.investigation.finished"
    ]
    assert len(finished) == 1
    assert finished[0].outcome == "completed"  # type: ignore[attr-defined]
    assert finished[0].run_id == run_id  # type: ignore[attr-defined]
    assert finished[0].duration_ms >= 0  # type: ignore[attr-defined]


def test_investigate_task_ignores_invalid_propagated_request_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings()
    _stub_context(monkeypatch, settings)
    observed: list[str | None] = []

    def fake_execute(**_kwargs: object) -> ExecutionResult:
        observed.append(get_request_id())
        return ExecutionResult(outcome="completed")

    monkeypatch.setattr(tasks_module, "execute_investigation_job", fake_execute)
    task = _FakeTask()
    task.request = SimpleNamespace(
        id="task-2",
        retries=0,
        headers={"request_id": "bad id\ninjection"},
    )

    assert tasks_module.investigate_run_task(task, str(uuid.uuid4()), False) == {  # type: ignore[arg-type]
        "status": "completed",
        "error_code": "",
    }
    assert observed == ["task-2"]
    assert get_request_id() is None


def test_investigate_task_does_not_retry_success_or_non_retryable_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings()
    _stub_context(monkeypatch, settings)
    results = iter(
        [
            ExecutionResult(outcome="completed"),
            ExecutionResult(outcome="failed", should_retry=False, error_code="other"),
            ExecutionResult(outcome="existing"),
        ]
    )
    monkeypatch.setattr(tasks_module, "execute_investigation_job", lambda **_kwargs: next(results))
    run_id = str(uuid.uuid4())

    success = _FakeTask()
    assert tasks_module.investigate_run_task(success, run_id, False) == {  # type: ignore[arg-type]
        "status": "completed",
        "error_code": "",
    }
    terminal = _FakeTask()
    assert tasks_module.investigate_run_task(terminal, run_id, False) == {  # type: ignore[arg-type]
        "status": "failed",
        "error_code": "other",
    }
    existing = _FakeTask()
    assert tasks_module.investigate_run_task(existing, run_id, False) == {  # type: ignore[arg-type]
        "status": "existing",
        "error_code": "",
    }
    assert success.retry_calls == []
    assert terminal.retry_calls == []
    assert existing.retry_calls == []


@pytest.mark.parametrize(
    ("retry_index", "expected"),
    [(0, 15), (1, 30), (2, 60), (3, 120), (4, 240), (5, 300), (20, 300)],
)
def test_retry_delay_seconds_is_exponential_and_capped(retry_index: int, expected: int) -> None:
    settings = _settings(
        investigation_retry_base_seconds=15,
        investigation_retry_max_seconds=300,
    )
    assert tasks_module.retry_delay_seconds(settings, retry_index) == expected


class _FakeSessionContext:
    def __enter__(self) -> object:
        return object()

    def __exit__(self, *_args: object) -> bool:
        return False


class _FakeSessionFactory:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> _FakeSessionContext:
        self.calls += 1
        return _FakeSessionContext()


def test_purge_task_stops_after_short_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(log_purge_batch_size=2, log_purge_max_batches=3)
    factory = _FakeSessionFactory()
    context = SimpleNamespace(settings=settings, session_factory=factory, storage=object())
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)
    monkeypatch.setattr(tasks_module, "build_worker_context", lambda _settings: context)
    calls: list[int] = []
    results = iter([2, 1])

    def fake_purge(_db: object, *, storage: object, batch_size: int) -> int:
        assert storage is context.storage
        calls.append(batch_size)
        return next(results)

    monkeypatch.setattr(tasks_module.workflow_logs, "purge_expired_logs", fake_purge)

    assert tasks_module.purge_expired_logs_task() == {"deleted": 3}
    assert calls == [2, 2]
    assert factory.calls == 1


def test_purge_task_stops_at_max_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(log_purge_batch_size=10, log_purge_max_batches=3)
    factory = _FakeSessionFactory()
    context = SimpleNamespace(settings=settings, session_factory=factory, storage=object())
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)
    monkeypatch.setattr(tasks_module, "build_worker_context", lambda _settings: context)
    calls = 0

    def fake_purge(_db: object, *, storage: object, batch_size: int) -> int:
        nonlocal calls
        calls += 1
        return 10

    monkeypatch.setattr(tasks_module.workflow_logs, "purge_expired_logs", fake_purge)

    assert tasks_module.purge_expired_logs_task() == {"deleted": 30}
    assert calls == 3


def test_recover_task_commits_plan_then_publishes_requeued_tasks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings()
    commits: list[str] = []

    db = SimpleNamespace()

    def commit() -> None:
        commits.append("commit")

    db.commit = commit  # type: ignore[attr-defined]

    class _DbContext:
        def __enter__(self) -> SimpleNamespace:
            return db

        def __exit__(self, *_args: object) -> bool:
            return False

    class _Factory:
        def __call__(self) -> _DbContext:
            return _DbContext()

    context = SimpleNamespace(settings=settings, session_factory=_Factory(), storage=object())
    monkeypatch.setattr(tasks_module, "get_settings", lambda: settings)
    monkeypatch.setattr(tasks_module, "build_worker_context", lambda _settings: context)
    dispatcher = object()
    monkeypatch.setattr(tasks_module, "build_task_dispatcher", lambda _settings: dispatcher)
    task = InvestigationTask(run_id=uuid.uuid4(), task_id="recovered-task")
    monkeypatch.setattr(
        tasks_module,
        "recover_stale_investigation_jobs",
        lambda _db, *, settings: RecoveryPlan(failed=2, requeued=(task,)),
    )
    published: list[tuple[object, object, object]] = []

    def fake_publish(db: object, actual_dispatcher: object, tasks: object) -> int:
        commits.append("publish")
        published.append((db, actual_dispatcher, tasks))
        return 1

    monkeypatch.setattr(tasks_module, "publish_investigation_tasks", fake_publish)

    result = tasks_module.recover_stale_investigations_task()

    assert result == {"failed": 2, "requeued": 1, "published": 1}
    assert commits == ["commit", "publish"]
    assert published[0][1] is dispatcher
    assert published[0][2] == (task,)


def test_worker_context_reuses_cached_engine_per_settings(tmp_path: Path) -> None:
    settings = _settings(log_storage_local_root=tmp_path / "logs")
    _cached_engine.cache_clear()
    try:
        first = build_worker_context(settings)
        second = build_worker_context(settings)
        assert first.session_factory.kw["bind"] is second.session_factory.kw["bind"]
        assert first.settings is settings
        assert isinstance(first.storage, LocalLogStorage)
        first.session_factory.kw["bind"].dispose()
    finally:
        _cached_engine.cache_clear()


def test_worker_context_uses_injected_settings_defaults(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = _settings(log_storage_local_root=tmp_path / "logs2")
    monkeypatch.setattr("app.orchestration.worker.get_settings", lambda: settings)
    _cached_engine.cache_clear()
    try:
        context = build_worker_context()
        assert context.settings is settings
        assert isinstance(context.storage, LocalLogStorage)
        context.session_factory.kw["bind"].dispose()
    finally:
        _cached_engine.cache_clear()
