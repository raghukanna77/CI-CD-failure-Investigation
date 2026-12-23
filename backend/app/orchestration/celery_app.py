"""Celery application factory and worker/beat entry point.

Redis is the broker only: ``result_backend`` is intentionally disabled and
``task_ignore_result`` is set so PostgreSQL (``investigation_jobs``) remains the
single source of truth for task status.

Run workers/beat with::

    uv run celery -A app.orchestration.celery_app:celery_app worker -Q investigations
    uv run celery -A app.orchestration.celery_app:celery_app beat
"""

from __future__ import annotations

from celery import Celery

from app.core.config import Settings, get_settings
from app.orchestration.constants import (
    INVESTIGATE_TASK_NAME,
    PURGE_EXPIRED_LOGS_TASK_NAME,
    RECOVER_INVESTIGATIONS_TASK_NAME,
)


def create_celery_app(settings: Settings) -> Celery:
    broker_url = settings.redis_url_value
    eager = settings.celery_task_always_eager
    if settings.celery_enabled and broker_url is None and not eager:
        raise ValueError("REDIS_URL is required for Celery orchestration")

    app = Celery("ci_failure_investigator", broker=broker_url or "memory://")
    app.conf.update(
        broker_url=broker_url or "memory://",
        result_backend=None,
        task_ignore_result=True,
        task_store_eager_result=False,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_default_queue=settings.celery_task_queue,
        task_routes={
            INVESTIGATE_TASK_NAME: {"queue": settings.celery_task_queue},
            PURGE_EXPIRED_LOGS_TASK_NAME: {"queue": settings.celery_task_queue},
            RECOVER_INVESTIGATIONS_TASK_NAME: {"queue": settings.celery_task_queue},
        },
        task_always_eager=eager,
        task_eager_propagates=eager,
        broker_connection_retry_on_startup=True,
        task_soft_time_limit=settings.investigation_task_soft_time_limit_seconds,
        task_time_limit=settings.investigation_task_time_limit_seconds,
        beat_schedule={
            "purge-expired-logs": {
                "task": PURGE_EXPIRED_LOGS_TASK_NAME,
                "schedule": float(settings.log_purge_interval_minutes * 60),
            },
            "recover-stale-investigations": {
                "task": RECOVER_INVESTIGATIONS_TASK_NAME,
                "schedule": float(settings.investigation_recovery_interval_seconds),
            },
        },
    )

    from app.orchestration.tasks import register_tasks

    register_tasks(app)
    return app


# Module-level instance for the ``celery -A`` CLI. Importing this module does
# not open a broker connection.
celery_app = create_celery_app(get_settings())
