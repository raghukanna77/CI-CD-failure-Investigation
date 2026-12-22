"""Pull-based workflow metadata and log retrieval.

Webhooks keep run metadata fresh, but they can be missed (initial install, an
outage, a repository added later). These functions let a caller pull recent
runs and jobs directly from GitHub and fetch job logs on demand.

Log safety pipeline, in order:

1. GitHub is asked for at most ``LOG_MAX_BYTES``; a truncated download is
   rejected rather than silently storing a partial log.
2. Bytes are decoded as UTF-8 with replacement, terminal control sequences are
   stripped and known secret shapes are redacted.
3. The **redacted** text is written to object storage; only its metadata and a
   server-generated storage key are written to PostgreSQL.
4. Reads apply ``LOG_RESPONSE_MAX_BYTES`` and never return the storage key.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    LogExpiredError,
    LogStorageError,
    LogTooLargeError,
    NotFoundError,
    UpstreamServiceError,
)
from app.integrations.github_app import GitHubAppClient
from app.models.github import Repository
from app.models.workflow import WorkflowJob, WorkflowLog, WorkflowRun
from app.parsing.logs import ParsedLog, parse_log
from app.repositories.workflows import get_log_for_job, list_jobs_for_run
from app.schemas.webhooks import WorkflowJobData, WorkflowRunData
from app.security.redaction import sanitize_log
from app.services.workflow_ingestion import upsert_workflow_job, upsert_workflow_run
from app.storage.logs import LogStorage, validate_storage_key

logger = logging.getLogger(__name__)

FAILED_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure", "cancelled"})


@dataclass(frozen=True)
class RunSyncSummary:
    runs_synced: int
    jobs_synced: int


@dataclass(frozen=True)
class LogFetchSummary:
    stored: int
    skipped: int
    failed: int


def _utcnow() -> datetime:
    return datetime.now(UTC)


def storage_key_for(repository_id: uuid.UUID, job_id: uuid.UUID) -> str:
    """Deterministic, server-generated key; no user or GitHub input is used."""
    return validate_storage_key(f"repos/{repository_id}/jobs/{job_id}.log")


def _ensure_installation_active(repository: Repository) -> None:
    if repository.installation.suspended_at is not None:
        raise ConflictError("The GitHub installation is suspended.")


def _parse_run(raw: dict[str, Any]) -> WorkflowRunData:
    try:
        return WorkflowRunData.model_validate(raw)
    except ValidationError as exc:
        raise UpstreamServiceError("GitHub returned an unexpected workflow run payload.") from exc


def _parse_job(raw: dict[str, Any]) -> WorkflowJobData:
    try:
        return WorkflowJobData.model_validate(raw)
    except ValidationError as exc:
        raise UpstreamServiceError("GitHub returned an unexpected workflow job payload.") from exc


def sync_repository_runs(
    db: Session,
    *,
    client: GitHubAppClient,
    settings: Settings,
    repository: Repository,
) -> RunSyncSummary:
    """Pull the most recent workflow runs and their jobs for a repository."""
    _ensure_installation_active(repository)
    installation = repository.installation
    raw_runs = client.list_workflow_runs(
        installation.installation_id,
        repository.full_name,
        limit=settings.log_sync_max_runs,
    )

    runs_synced = 0
    jobs_synced = 0
    for raw_run in raw_runs:
        run_data = _parse_run(raw_run)
        run = upsert_workflow_run(db, repository, run_data)
        runs_synced += 1

        raw_jobs = client.list_run_jobs(
            installation.installation_id,
            repository.full_name,
            run.github_run_id,
            run_attempt=run.run_attempt,
            limit=settings.log_fetch_max_jobs_per_run,
        )
        for raw_job in raw_jobs:
            job_data = _parse_job(raw_job)
            # The endpoint is scoped to the run attempt; ignore anything that
            # does not match instead of attaching a job to the wrong attempt.
            if job_data.run_id != run.github_run_id or job_data.run_attempt != run.run_attempt:
                continue
            upsert_workflow_job(db, run, job_data)
            jobs_synced += 1

    db.flush()
    return RunSyncSummary(runs_synced=runs_synced, jobs_synced=jobs_synced)


def _is_fresh(log: WorkflowLog | None, now: datetime) -> bool:
    return log is not None and log.expires_at is not None and log.expires_at > now


def fetch_job_log(
    db: Session,
    *,
    client: GitHubAppClient,
    settings: Settings,
    storage: LogStorage,
    repository: Repository,
    job: WorkflowJob,
    force: bool = False,
) -> WorkflowLog:
    """Download, redact and store one job log, returning its metadata row."""
    _ensure_installation_active(repository)
    now = _utcnow()
    existing = get_log_for_job(db, job.id)
    if existing is not None and not force and _is_fresh(existing, now):
        return existing

    if job.status is not None and job.status != "completed":
        raise BadRequestError("Only completed jobs have downloadable logs.")

    download = client.download_job_log(
        repository.installation.installation_id,
        repository.full_name,
        job.github_job_id,
        max_bytes=settings.log_max_bytes,
    )
    if download.truncated or (
        download.content_length is not None and download.content_length > settings.log_max_bytes
    ):
        raise LogTooLargeError()

    decoded = download.content.decode("utf-8", errors="replace")
    sanitized = sanitize_log(decoded, max_lines=settings.log_max_lines)
    stored = sanitized.text.encode("utf-8")
    if len(stored) > settings.log_max_bytes:
        raise LogTooLargeError()

    key = storage_key_for(repository.id, job.id)
    storage.save(key, stored)

    fetched_at = _utcnow()
    expires_at = fetched_at + timedelta(days=settings.log_retention_days)
    if existing is None:
        log = WorkflowLog(workflow_job_id=job.id, storage_key=key)
        db.add(log)
    else:
        log = existing

    log.storage_key = key
    log.size_bytes = len(stored)
    log.sha256 = hashlib.sha256(stored).hexdigest()
    log.redaction_version = sanitized.version
    log.content_type = "text/plain"
    log.is_truncated = sanitized.truncated
    log.fetched_at = fetched_at
    log.expires_at = expires_at
    db.flush()
    return log


def fetch_run_logs(
    db: Session,
    *,
    client: GitHubAppClient,
    settings: Settings,
    storage: LogStorage,
    repository: Repository,
    run: WorkflowRun,
    force: bool = False,
) -> LogFetchSummary:
    """Fetch logs for the failed jobs of a run, bounded per run.

    Per-job failures do not abort the batch; they are counted and logged by
    job id only (never by log content).
    """
    _ensure_installation_active(repository)
    now = _utcnow()
    eligible = [
        job
        for job in list_jobs_for_run(db, run.id)
        if job.status == "completed" and (job.conclusion or "") in FAILED_CONCLUSIONS
    ][: settings.log_fetch_max_jobs_per_run]

    stored = 0
    skipped = 0
    failed = 0
    for job in eligible:
        if not force and _is_fresh(job.log, now):
            skipped += 1
            continue
        try:
            fetch_job_log(
                db,
                client=client,
                settings=settings,
                storage=storage,
                repository=repository,
                job=job,
                force=force,
            )
            stored += 1
        except (LogTooLargeError, NotFoundError, UpstreamServiceError, LogStorageError) as exc:
            logger.warning(
                "Log retrieval failed for job %s (%s)", job.github_job_id, type(exc).__name__
            )
            failed += 1

    db.flush()
    return LogFetchSummary(stored=stored, skipped=skipped, failed=failed)


def read_job_log(
    *,
    storage: LogStorage,
    settings: Settings,
    log: WorkflowLog,
    now: datetime | None = None,
) -> tuple[str, bool]:
    """Return redacted log text bounded for API responses and a truncated flag."""
    current = now or _utcnow()
    if log.expires_at is not None and log.expires_at <= current:
        raise LogExpiredError()
    data = storage.read(log.storage_key)
    truncated = len(data) > settings.log_response_max_bytes
    if truncated:
        data = data[: settings.log_response_max_bytes]
    # Truncation may split a multi-byte character; ignore the dangling bytes.
    return data.decode("utf-8", errors="ignore"), truncated


def parse_stored_log(
    *,
    storage: LogStorage,
    settings: Settings,
    log: WorkflowLog,
    now: datetime | None = None,
) -> ParsedLog:
    """Parse the full stored, redacted artifact into bounded failure signals."""
    current = now or _utcnow()
    if log.expires_at is not None and log.expires_at <= current:
        raise LogExpiredError()
    data = storage.read(log.storage_key)
    if len(data) > settings.log_max_bytes:
        data = data[: settings.log_max_bytes]
    text = data.decode("utf-8", errors="ignore")
    return parse_log(
        text,
        max_lines=settings.log_max_lines,
        max_line_chars=settings.log_parse_max_line_chars,
    )


def purge_expired_logs(
    db: Session, *, storage: LogStorage, now: datetime | None = None, batch_size: int = 100
) -> int:
    """Delete expired log artifacts and their metadata rows.

    If storage deletion fails the metadata row is kept so a later run retries,
    rather than leaving an unreachable orphan object.
    """
    current = now or _utcnow()
    logs = list(
        db.scalars(
            select(WorkflowLog)
            .where(WorkflowLog.expires_at.is_not(None), WorkflowLog.expires_at <= current)
            .limit(batch_size)
        ).all()
    )
    deleted = 0
    for log in logs:
        try:
            storage.delete(log.storage_key)
        except LogStorageError:
            logger.warning("Expired log artifact could not be deleted; will retry later")
            continue
        db.delete(log)
        deleted += 1
    db.commit()
    return deleted
