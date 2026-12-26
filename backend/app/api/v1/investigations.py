"""Investigation classification endpoints.

Routes resolve the repository and workflow run through tenant-scoped
dependencies first, so cross-tenant ids return 404. Viewers can read reports;
developers can trigger deterministic classification.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import (
    DbSession,
    LogStorageDep,
    RepositoryAccess,
    SettingsDep,
    TaskDispatcherDep,
    require_repository_role,
)
from app.core.exceptions import NotFoundError, OrchestrationNotConfiguredError
from app.models.enums import ComparisonType, OrganizationRole
from app.repositories import investigations as investigation_repo
from app.repositories import workflows as workflow_repo
from app.schemas.investigations import (
    EvidenceItemOut,
    FailureClassificationOut,
    HistoricalComparisonOut,
    HypothesisEvidenceOut,
    InvestigationJobOut,
    InvestigationReportOut,
    RootCauseHypothesisOut,
)
from app.services.audit import record_audit, request_audit_metadata
from app.services.investigation_jobs import (
    enqueue_investigation,
    publish_investigation_tasks,
)
from app.services.investigations import classify_run

router = APIRouter(prefix="/repositories", tags=["investigations"])

ViewerRepository = Annotated[
    RepositoryAccess, Depends(require_repository_role(OrganizationRole.VIEWER))
]
DeveloperRepository = Annotated[
    RepositoryAccess, Depends(require_repository_role(OrganizationRole.DEVELOPER))
]

_COMPARISON_ORDER = {
    ComparisonType.PREVIOUS_SUCCESS: 0,
    ComparisonType.PREVIOUS_FAILURE: 1,
    ComparisonType.SAME_BRANCH_SUCCESS: 2,
}


def _hypothesis_out(hypothesis) -> RootCauseHypothesisOut:
    links = sorted(
        (
            HypothesisEvidenceOut(
                evidence_id=link.evidence_id,
                relationship=link.link_type,
            )
            for link in hypothesis.evidence_links
        ),
        key=lambda item: str(item.evidence_id),
    )
    return RootCauseHypothesisOut(
        id=hypothesis.id,
        rank=hypothesis.rank,
        category=hypothesis.category,
        description=hypothesis.description,
        confidence=float(hypothesis.confidence),
        uncertainty_note=hypothesis.uncertainty_note,
        recommended_next_step=hypothesis.recommended_next_step,
        created_at=hypothesis.created_at,
        evidence=links,
    )


def _report_out(report) -> InvestigationReportOut:
    classifications = [
        FailureClassificationOut.model_validate(item) for item in report.classifications
    ]
    classifications.sort(
        key=lambda item: (not item.is_primary, -item.confidence, item.category.value)
    )
    comparisons = [HistoricalComparisonOut.model_validate(item) for item in report.comparisons]
    comparisons.sort(
        key=lambda item: (
            _COMPARISON_ORDER.get(item.comparison_type, 99),
            str(item.baseline_workflow_run_id or ""),
        )
    )
    evidence = [EvidenceItemOut.model_validate(item) for item in report.evidence]
    evidence.sort(
        key=lambda item: (
            -item.relevance,
            item.source_type.value,
            str(item.workflow_job_id or ""),
            item.line_start if item.line_start is not None else -1,
            item.evidence_type.value,
            item.message,
        )
    )
    hypotheses = [_hypothesis_out(item) for item in report.hypotheses]
    hypotheses.sort(key=lambda item: item.rank)
    return InvestigationReportOut(
        id=report.id,
        investigation_job_id=report.investigation_job_id,
        workflow_run_id=report.workflow_run_id,
        summary=report.summary,
        primary_category=report.primary_category,
        overall_confidence=(
            float(report.overall_confidence) if report.overall_confidence is not None else None
        ),
        engine_version=report.engine_version,
        generated_at=report.generated_at,
        classifications=classifications,
        comparisons=comparisons,
        evidence=evidence,
        hypotheses=hypotheses,
    )


@router.post(
    "/{repository_id}/runs/{run_id}/investigation",
    response_model=InvestigationReportOut,
    summary="Classify a workflow run deterministically (inline/manual path)",
    description=(
        "Runs the bounded deterministic investigation synchronously in the API "
        "process for explicit manual use. Automatic webhook investigations and "
        "`POST .../investigation/queue` use Celery workers in production."
    ),
)
def classify_workflow_run(
    run_id: uuid.UUID,
    request: Request,
    access: DeveloperRepository,
    db: DbSession,
    settings: SettingsDep,
    storage: LogStorageDep,
    force: bool = False,
) -> InvestigationReportOut:
    run = workflow_repo.get_run(db, access.repository.id, run_id)
    if run is None:
        raise NotFoundError("Workflow run not found.")
    report = classify_run(
        db,
        storage=storage,
        settings=settings,
        run=run,
        force=force,
    )
    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="investigation.classified",
        organization_id=access.repository.installation.organization_id,
        actor_user_id=access.membership.user_id,
        resource_type="workflow_run",
        resource_id=run.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={
            "mode": "inline",
            "force": force,
            "report_id": str(report.id),
            "engine_version": report.engine_version,
            "primary_category": report.primary_category.value,
        },
    )
    db.commit()
    return _report_out(report)


@router.post(
    "/{repository_id}/runs/{run_id}/investigation/queue",
    response_model=InvestigationJobOut,
    status_code=202,
    summary="Queue an asynchronous investigation for a workflow run",
    description=(
        "Creates or reuses the durable investigation job row and publishes a "
        "Celery task. Duplicate requests while a job is queued/running are "
        "idempotent. Requires ORCHESTRATION_BACKEND=celery."
    ),
)
def queue_workflow_run_investigation(
    run_id: uuid.UUID,
    request: Request,
    access: DeveloperRepository,
    db: DbSession,
    settings: SettingsDep,
    dispatcher: TaskDispatcherDep,
    force: bool = False,
) -> InvestigationJobOut:
    if not settings.celery_enabled or dispatcher is None:
        raise OrchestrationNotConfiguredError()
    run = workflow_repo.get_run(db, access.repository.id, run_id)
    if run is None:
        raise NotFoundError("Workflow run not found.")
    result = enqueue_investigation(
        db,
        run=run,
        settings=settings,
        force=force,
        retry_failed=True,
    )
    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="investigation.queued",
        organization_id=access.repository.installation.organization_id,
        actor_user_id=access.membership.user_id,
        resource_type="workflow_run",
        resource_id=run.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={
            "source": "api",
            "force": force,
            "job_id": str(result.job.id),
            "published": result.task is not None,
        },
    )
    db.commit()
    if result.task is not None:
        publish_investigation_tasks(db, dispatcher, (result.task,))
        db.refresh(result.job)
    return InvestigationJobOut.model_validate(result.job)


@router.get(
    "/{repository_id}/runs/{run_id}/investigation/status",
    response_model=InvestigationJobOut,
    summary="Get investigation job status for a workflow run",
)
def get_workflow_run_investigation_status(
    run_id: uuid.UUID,
    access: ViewerRepository,
    db: DbSession,
) -> InvestigationJobOut:
    run = workflow_repo.get_run(db, access.repository.id, run_id)
    if run is None:
        raise NotFoundError("Workflow run not found.")
    job = investigation_repo.get_job_for_run(db, run.id)
    if job is None:
        raise NotFoundError("No investigation job exists for this run.")
    return InvestigationJobOut.model_validate(job)


@router.get(
    "/{repository_id}/runs/{run_id}/investigation",
    response_model=InvestigationReportOut,
    summary="Get the latest investigation report for a workflow run",
)
def get_workflow_run_investigation(
    run_id: uuid.UUID,
    request: Request,
    access: ViewerRepository,
    db: DbSession,
    settings: SettingsDep,
) -> InvestigationReportOut:
    run = workflow_repo.get_run(db, access.repository.id, run_id)
    if run is None:
        raise NotFoundError("Workflow run not found.")
    report = investigation_repo.get_report_for_run(db, run.id)
    if report is None:
        raise NotFoundError("No investigation report exists for this run.")
    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="investigation.report_read",
        organization_id=access.repository.installation.organization_id,
        actor_user_id=access.membership.user_id,
        resource_type="workflow_run",
        resource_id=run.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={
            "report_id": str(report.id),
            "primary_category": report.primary_category.value,
        },
    )
    db.commit()
    return _report_out(report)
