"""Task publication abstraction.

The API and webhook layers depend on ``TaskDispatcher`` rather than Celery
directly, which keeps request handlers testable and lets the inline
orchestration mode run without Redis.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from celery import Celery

from app.core.config import Settings
from app.core.request_context import get_request_id, new_request_id
from app.orchestration.constants import INVESTIGATE_TASK_NAME


@dataclass(frozen=True)
class InvestigationTask:
    """A durable investigation request ready to be published to the broker."""

    run_id: uuid.UUID
    task_id: str
    force: bool = False


@runtime_checkable
class TaskDispatcher(Protocol):
    def enqueue_investigation(self, task: InvestigationTask) -> None: ...


class CeleryTaskDispatcher:
    def __init__(self, app: Celery, *, queue: str) -> None:
        self._app = app
        self._queue = queue

    def enqueue_investigation(self, task: InvestigationTask) -> None:
        # Use the registered task's apply_async so ``task_always_eager`` works
        # in tests; in normal mode this publishes to the configured queue.
        registered = self._app.tasks[INVESTIGATE_TASK_NAME]
        # Carry the request id in Celery headers (not the task payload) so
        # worker logs correlate with the API/webhook request that queued work.
        registered.apply_async(
            args=[str(task.run_id), task.force],
            task_id=task.task_id,
            queue=self._queue,
            headers={"request_id": get_request_id() or new_request_id()},
        )


def build_task_dispatcher(settings: Settings) -> TaskDispatcher | None:
    """Return a Celery dispatcher only when the celery backend is enabled."""
    if not settings.celery_enabled:
        return None
    from app.orchestration.celery_app import create_celery_app

    return CeleryTaskDispatcher(
        create_celery_app(settings),
        queue=settings.celery_task_queue,
    )
