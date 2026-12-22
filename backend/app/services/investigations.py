"""Deterministic investigation classification and historical comparison service.

Phase 8 persists the classification stage of an investigation: one
``investigation_jobs`` row per workflow run, an ``investigation_reports`` row,
and ranked ``failure_classifications``. Phase 9 adds bounded deterministic
``historical_comparisons`` against earlier completed runs of the same workflow.
Later phases add evidence items and hypotheses to the same report, and Phase 11
moves execution into Celery workers.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.analysis.classification import (
    CLASSIFICATION_ENGINE_VERSION,
    ClassificationResult,
    JobObservation,
    classify_failure,
)
from app.core.config import Settings
from app.core.exceptions import LogExpiredError
from app.models.enums import InvestigationStatus
from app.models.investigation import (
    FailureClassification,
    HistoricalComparison,
    InvestigationJob,
    InvestigationReport,
)
from app.models.workflow import WorkflowRun
from app.repositories.investigations import get_job_for_run, get_report_for_run
from app.repositories.workflows import list_jobs_for_run
from app.services.comparisons import build_historical_comparisons
from app.services.workflow_logs import parse_stored_log
from app.storage.logs import LogStorage

ENGINE_VERSION = CLASSIFICATION_ENGINE_VERSION


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _decimal(value: float) -> Decimal:
    return Decimal(f"{value:.3f}")


def _collect_observations(
    db: Session,
    *,
    storage: LogStorage,
    settings: Settings,
    run: WorkflowRun,
    now: datetime,
) -> tuple[list[JobObservation], list[str]]:
    observations: list[JobObservation] = []
    limitations: list[str] = []
    expired = 0
    for job in list_jobs_for_run(db, run.id):
        parsed = None
        if job.log is not None:
            try:
                parsed = parse_stored_log(storage=storage, settings=settings, log=job.log, now=now)
            except LogExpiredError:
                expired += 1
        observations.append(
            JobObservation(
                job_github_id=job.github_job_id,
                job_name=job.name,
                conclusion=job.conclusion,
                parsed_log=parsed,
            )
        )
    if expired:
        limitations.append(f"{expired} stored log(s) had expired and were not parsed.")
    return observations, limitations


def classify_run(
    db: Session,
    *,
    storage: LogStorage,
    settings: Settings,
    run: WorkflowRun,
    force: bool = False,
    now: datetime | None = None,
) -> InvestigationReport:
    """Classify a workflow run and persist the report/classifications.

    Idempotent: an existing report produced by the current engine version is
    returned unless ``force`` is set. Forced reclassification increments the
    job attempt and replaces the report's classifications.
    """
    existing_report = get_report_for_run(db, run.id)
    if (
        existing_report is not None
        and not force
        and existing_report.engine_version == ENGINE_VERSION
    ):
        return existing_report

    current = now or _utcnow()
    observations, extra_limitations = _collect_observations(
        db, storage=storage, settings=settings, run=run, now=current
    )
    result: ClassificationResult = classify_failure(observations, run_conclusion=run.conclusion)
    comparison_plans = build_historical_comparisons(
        db,
        storage=storage,
        settings=settings,
        run=run,
        target_observations=observations,
        now=current,
    )
    summary = result.summary
    if extra_limitations:
        summary = f"{summary} {' '.join(extra_limitations)}"
    baseline_count = sum(
        1 for plan in comparison_plans if plan.baseline_workflow_run_id is not None
    )
    if baseline_count:
        summary = f"{summary} Historical comparison: {baseline_count} earlier run(s) compared."
    else:
        summary = f"{summary} No earlier baseline run was available for comparison."

    job = get_job_for_run(db, run.id)
    if job is None:
        job = InvestigationJob(
            workflow_run_id=run.id,
            status=InvestigationStatus.RUNNING,
            attempt=1,
            started_at=current,
        )
        db.add(job)
        db.flush()
    else:
        job.status = InvestigationStatus.RUNNING
        job.attempt = (job.attempt or 0) + 1
        job.started_at = current
        job.completed_at = None
        job.error_code = None
        job.error_message = None
        db.flush()

    report = db.scalar(
        select(InvestigationReport).where(InvestigationReport.workflow_run_id == run.id)
    )
    if report is None:
        report = InvestigationReport(
            investigation_job_id=job.id,
            workflow_run_id=run.id,
        )
        db.add(report)
        db.flush()
    else:
        db.execute(
            delete(FailureClassification).where(
                FailureClassification.investigation_report_id == report.id
            )
        )
        db.execute(
            delete(HistoricalComparison).where(
                HistoricalComparison.investigation_report_id == report.id
            )
        )
        db.flush()

    report.summary = summary
    report.primary_category = result.primary_category
    report.overall_confidence = _decimal(result.overall_confidence)
    report.engine_version = ENGINE_VERSION
    report.generated_at = current

    for index, classification in enumerate(result.classifications):
        db.add(
            FailureClassification(
                investigation_report_id=report.id,
                category=classification.category,
                confidence=_decimal(classification.confidence),
                rule_id=classification.rule_id,
                explanation=classification.explanation,
                is_primary=index == 0,
            )
        )
    for plan in comparison_plans:
        db.add(
            HistoricalComparison(
                investigation_report_id=report.id,
                baseline_workflow_run_id=plan.baseline_workflow_run_id,
                comparison_type=plan.comparison_type,
                summary=plan.summary,
                details=plan.details,
                limitations=plan.limitations,
            )
        )

    job.status = InvestigationStatus.COMPLETED
    job.completed_at = current
    job.error_code = None
    job.error_message = None
    db.flush()

    refreshed = get_report_for_run(db, run.id)
    if refreshed is None:  # pragma: no cover - defensive
        raise RuntimeError("Investigation report disappeared after flush")
    return refreshed
