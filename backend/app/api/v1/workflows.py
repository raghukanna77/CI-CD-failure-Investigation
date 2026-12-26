"""Workflow run, job and stored-log endpoints.

All routes resolve the repository through ``require_repository_role`` first, so
cross-tenant ids return 404. Reading is available to viewers; pulling data from
GitHub requires the developer role.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import (
    DbSession,
    LogStorageDep,
    RepositoryAccess,
    SettingsDep,
    get_github_app_client,
    require_repository_role,
)
from app.core.exceptions import NotFoundError
from app.integrations.github_app import GitHubAppClient
from app.models.enums import OrganizationRole
from app.repositories import workflows as workflow_repo
from app.schemas.workflows import (
    LogFetchOut,
    ParsedLogOut,
    RunSyncOut,
    WorkflowLogContentOut,
    WorkflowLogMetadataOut,
    WorkflowRunDetailOut,
    WorkflowRunOut,
)
from app.services import workflow_logs
from app.services.audit import record_audit, request_audit_metadata
from app.services.workflow_logs import fetch_job_log, fetch_run_logs, sync_repository_runs

router = APIRouter(prefix="/repositories", tags=["workflows"])

ViewerRepository = Annotated[
    RepositoryAccess, Depends(require_repository_role(OrganizationRole.VIEWER))
]
DeveloperRepository = Annotated[
    RepositoryAccess, Depends(require_repository_role(OrganizationRole.DEVELOPER))
]
GitHubClientDep = Annotated[GitHubAppClient, Depends(get_github_app_client)]


def _run_detail(run) -> WorkflowRunDetailOut:
    detail = WorkflowRunDetailOut.model_validate(run)
    detail.jobs.sort(key=lambda job: job.github_job_id)
    for job in detail.jobs:
        job.steps.sort(key=lambda step: step.number)
    return detail


def _log_content(log, *, storage, settings) -> WorkflowLogContentOut:
    content, content_truncated = workflow_logs.read_job_log(
        storage=storage, settings=settings, log=log
    )
    metadata = WorkflowLogMetadataOut.model_validate(log)
    return WorkflowLogContentOut(
        **metadata.model_dump(),
        content=content,
        content_truncated=content_truncated,
    )


@router.get(
    "/{repository_id}/runs",
    response_model=list[WorkflowRunOut],
    summary="List workflow runs for a repository",
)
def list_workflow_runs(
    access: ViewerRepository,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    conclusion: Annotated[str | None, Query(max_length=32)] = None,
) -> list[WorkflowRunOut]:
    runs = workflow_repo.list_runs(db, access.repository.id, limit=limit, conclusion=conclusion)
    return [WorkflowRunOut.model_validate(run) for run in runs]


@router.get(
    "/{repository_id}/runs/{run_id}",
    response_model=WorkflowRunDetailOut,
    summary="Get a workflow run with jobs and steps",
)
def get_workflow_run(
    run_id: uuid.UUID,
    access: ViewerRepository,
    db: DbSession,
) -> WorkflowRunDetailOut:
    run = workflow_repo.get_run(db, access.repository.id, run_id)
    if run is None:
        raise NotFoundError("Workflow run not found.")
    return _run_detail(run)


@router.post(
    "/{repository_id}/runs/sync",
    response_model=RunSyncOut,
    summary="Pull recent workflow runs from GitHub",
)
def sync_workflow_runs(
    request: Request,
    access: DeveloperRepository,
    db: DbSession,
    settings: SettingsDep,
    client: GitHubClientDep,
) -> RunSyncOut:
    summary = sync_repository_runs(
        db,
        client=client,
        settings=settings,
        repository=access.repository,
    )
    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="workflow.runs_synced",
        organization_id=access.repository.installation.organization_id,
        actor_user_id=access.membership.user_id,
        resource_type="repository",
        resource_id=access.repository.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={"runs_synced": summary.runs_synced, "jobs_synced": summary.jobs_synced},
    )
    db.commit()
    return RunSyncOut(runs_synced=summary.runs_synced, jobs_synced=summary.jobs_synced)


@router.post(
    "/{repository_id}/runs/{run_id}/logs",
    response_model=LogFetchOut,
    summary="Fetch and redact failed-job logs for a run",
)
def fetch_workflow_run_logs(
    run_id: uuid.UUID,
    request: Request,
    access: DeveloperRepository,
    db: DbSession,
    settings: SettingsDep,
    client: GitHubClientDep,
    storage: LogStorageDep,
    force: bool = False,
) -> LogFetchOut:
    run = workflow_repo.get_run(db, access.repository.id, run_id)
    if run is None:
        raise NotFoundError("Workflow run not found.")
    summary = fetch_run_logs(
        db,
        client=client,
        settings=settings,
        storage=storage,
        repository=access.repository,
        run=run,
        force=force,
    )
    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="workflow.run_logs_fetched",
        organization_id=access.repository.installation.organization_id,
        actor_user_id=access.membership.user_id,
        resource_type="workflow_run",
        resource_id=run.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={
            "force": force,
            "stored": summary.stored,
            "skipped": summary.skipped,
            "failed": summary.failed,
        },
    )
    db.commit()
    return LogFetchOut(stored=summary.stored, skipped=summary.skipped, failed=summary.failed)


@router.post(
    "/{repository_id}/jobs/{job_id}/log",
    response_model=WorkflowLogMetadataOut,
    summary="Fetch and redact one job log",
)
def fetch_workflow_job_log(
    job_id: uuid.UUID,
    request: Request,
    access: DeveloperRepository,
    db: DbSession,
    settings: SettingsDep,
    client: GitHubClientDep,
    storage: LogStorageDep,
    force: bool = False,
) -> WorkflowLogMetadataOut:
    job = workflow_repo.get_job(db, access.repository.id, job_id)
    if job is None:
        raise NotFoundError("Workflow job not found.")
    log = fetch_job_log(
        db,
        client=client,
        settings=settings,
        storage=storage,
        repository=access.repository,
        job=job,
        force=force,
    )
    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="workflow.job_log_fetched",
        organization_id=access.repository.installation.organization_id,
        actor_user_id=access.membership.user_id,
        resource_type="workflow_job",
        resource_id=job.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={
            "force": force,
            "size_bytes": log.size_bytes,
            "is_truncated": bool(log.is_truncated),
        },
    )
    db.commit()
    db.refresh(log)
    return WorkflowLogMetadataOut.model_validate(log)


@router.get(
    "/{repository_id}/jobs/{job_id}/log",
    response_model=WorkflowLogContentOut,
    summary="Read the stored, redacted log for a job",
)
def read_workflow_job_log(
    job_id: uuid.UUID,
    request: Request,
    access: ViewerRepository,
    db: DbSession,
    settings: SettingsDep,
    storage: LogStorageDep,
) -> WorkflowLogContentOut:
    job = workflow_repo.get_job(db, access.repository.id, job_id)
    if job is None:
        raise NotFoundError("Workflow job not found.")
    log = job.log
    if log is None:
        raise NotFoundError("No stored log exists for this job.")
    content = _log_content(log, storage=storage, settings=settings)
    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="workflow.log_read",
        organization_id=access.repository.installation.organization_id,
        actor_user_id=access.membership.user_id,
        resource_type="workflow_job",
        resource_id=job.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={"content_truncated": content.content_truncated},
    )
    db.commit()
    return content


@router.get(
    "/{repository_id}/jobs/{job_id}/log/analysis",
    response_model=ParsedLogOut,
    summary="Parse the stored log into deterministic failure signals",
)
def analyze_workflow_job_log(
    job_id: uuid.UUID,
    request: Request,
    access: ViewerRepository,
    db: DbSession,
    settings: SettingsDep,
    storage: LogStorageDep,
) -> ParsedLogOut:
    job = workflow_repo.get_job(db, access.repository.id, job_id)
    if job is None:
        raise NotFoundError("Workflow job not found.")
    log = job.log
    if log is None:
        raise NotFoundError("No stored log exists for this job.")
    parsed = workflow_logs.parse_stored_log(storage=storage, settings=settings, log=log)
    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="workflow.log_analysis_read",
        organization_id=access.repository.installation.organization_id,
        actor_user_id=access.membership.user_id,
        resource_type="workflow_job",
        resource_id=job.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={"signal_count": len(parsed.signals), "truncated": parsed.truncated},
    )
    db.commit()
    return ParsedLogOut.model_validate(parsed)
