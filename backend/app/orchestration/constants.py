"""Stable Celery task names shared by producers, workers and tests."""

from __future__ import annotations

INVESTIGATE_TASK_NAME = "ci_failure_investigator.investigate_run"
PURGE_EXPIRED_LOGS_TASK_NAME = "ci_failure_investigator.purge_expired_logs"
RECOVER_INVESTIGATIONS_TASK_NAME = "ci_failure_investigator.recover_stale_investigations"
