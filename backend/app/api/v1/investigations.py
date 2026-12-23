"""Investigation classification endpoints.

Routes resolve the repository and workflow run through tenant-scoped
dependencies first, so cross-tenant ids return 404. Viewers can read reports;
developers can trigger deterministic classification.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import (
    DbSession,
    LogStorageDep,
    RepositoryAccess,
    SettingsDep,
    require_repository_role,
)
from app.core.exceptions import NotFoundError
from app.models.enums import ComparisonType, OrganizationRole
from app.repositories import investigations as investigation_repo
from app.repositories import workflows as workflow_repo
from app.schemas.investigations import (
    EvidenceItemOut,
    FailureClassificationOut,
    HistoricalComparisonOut,
    HypothesisEvidenceOut,
    InvestigationReportOut,
    RootCauseHypothesisOut,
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
    summary="Classify a workflow run deterministically",
)
def classify_workflow_run(
    run_id: uuid.UUID,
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
    db.commit()
    return _report_out(report)


@router.get(
    "/{repository_id}/runs/{run_id}/investigation",
    response_model=InvestigationReportOut,
    summary="Get the latest investigation report for a workflow run",
)
def get_workflow_run_investigation(
    run_id: uuid.UUID,
    access: ViewerRepository,
    db: DbSession,
) -> InvestigationReportOut:
    run = workflow_repo.get_run(db, access.repository.id, run_id)
    if run is None:
        raise NotFoundError("Workflow run not found.")
    report = investigation_repo.get_report_for_run(db, run.id)
    if report is None:
        raise NotFoundError("No investigation report exists for this run.")
    return _report_out(report)
