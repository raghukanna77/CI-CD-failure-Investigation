"""Deterministic investigation classification, comparison and evidence service.

Phase 8 persists the classification stage of an investigation: one
``investigation_jobs`` row per workflow run, an ``investigation_reports`` row,
and ranked ``failure_classifications``. Phase 9 adds bounded deterministic
``historical_comparisons`` against earlier completed runs of the same workflow.
Phase 10 persists bounded ``evidence_items`` and deterministic
``root_cause_hypotheses`` linked through ``hypothesis_evidence``. Phase 11 adds
the Celery worker/queue lifecycle in ``app.services.investigation_jobs``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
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
from app.analysis.comparison import FAILED_CONCLUSIONS
from app.analysis.hypotheses import (
    FailedStep,
    build_investigation_narrative,
)
from app.core.config import Settings
from app.core.exceptions import LogExpiredError
from app.core.metrics import record_investigation_outcome
from app.models.enums import EvidenceSource, InvestigationStatus
from app.models.investigation import (
    EvidenceItem,
    FailureClassification,
    HistoricalComparison,
    HypothesisEvidence,
    InvestigationJob,
    InvestigationReport,
    RootCauseHypothesis,
)
from app.models.workflow import WorkflowRun
from app.repositories.investigations import get_report_for_run
from app.repositories.workflows import list_jobs_for_run_with_details
from app.services.comparisons import build_historical_comparisons
from app.services.workflow_logs import parse_stored_log
from app.storage.logs import LogStorage

ENGINE_VERSION = CLASSIFICATION_ENGINE_VERSION


@dataclass
class _ObservationBundle:
    observations: list[JobObservation]
    limitations: list[str]
    job_refs: dict[int, tuple[uuid.UUID, uuid.UUID | None]]
    step_refs: dict[tuple[int, int], uuid.UUID]
    failed_steps: list[FailedStep]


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
) -> _ObservationBundle:
    observations: list[JobObservation] = []
    limitations: list[str] = []
    job_refs: dict[int, tuple[uuid.UUID, uuid.UUID | None]] = {}
    step_refs: dict[tuple[int, int], uuid.UUID] = {}
    failed_steps: list[FailedStep] = []
    expired = 0
    for job in list_jobs_for_run_with_details(db, run.id):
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
        job_refs[job.github_job_id] = (job.id, job.log.id if job.log is not None else None)
        for step in job.steps:
            step_refs[(job.github_job_id, step.number)] = step.id
            if (step.conclusion or "") in FAILED_CONCLUSIONS:
                failed_steps.append(
                    FailedStep(
                        job_github_id=job.github_job_id,
                        job_name=job.name,
                        step_number=step.number,
                        step_name=step.name,
                        conclusion=step.conclusion,
                    )
                )
    if expired:
        limitations.append(f"{expired} stored log(s) had expired and were not parsed.")
    return _ObservationBundle(
        observations=observations,
        limitations=limitations,
        job_refs=job_refs,
        step_refs=step_refs,
        failed_steps=failed_steps,
    )


def persist_report(
    db: Session,
    *,
    storage: LogStorage,
    settings: Settings,
    run: WorkflowRun,
    job: InvestigationJob,
    now: datetime,
) -> InvestigationReport:
    """Build and persist the deterministic report for ``run``.

    The caller owns the job state transition (running/completed) and the
    transaction boundary. Existing child rows are replaced atomically so a
    forced reclassification never leaves stale evidence, hypotheses or
    comparisons behind.
    """
    bundle = _collect_observations(db, storage=storage, settings=settings, run=run, now=now)
    observations = bundle.observations
    extra_limitations = bundle.limitations
    result: ClassificationResult = classify_failure(observations, run_conclusion=run.conclusion)
    comparison_plans = build_historical_comparisons(
        db,
        storage=storage,
        settings=settings,
        run=run,
        target_observations=observations,
        now=now,
    )
    narrative = build_investigation_narrative(
        result,
        comparisons=tuple(comparison_plans),
        failed_steps=bundle.failed_steps,
        limitations=tuple(extra_limitations),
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
            delete(HypothesisEvidence).where(
                HypothesisEvidence.hypothesis_id.in_(
                    select(RootCauseHypothesis.id).where(
                        RootCauseHypothesis.investigation_report_id == report.id
                    )
                )
            )
        )
        db.execute(
            delete(HypothesisEvidence).where(
                HypothesisEvidence.evidence_id.in_(
                    select(EvidenceItem.id).where(EvidenceItem.investigation_report_id == report.id)
                )
            )
        )
        db.execute(
            delete(RootCauseHypothesis).where(
                RootCauseHypothesis.investigation_report_id == report.id
            )
        )
        db.execute(delete(EvidenceItem).where(EvidenceItem.investigation_report_id == report.id))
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
    report.generated_at = now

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

    evidence_rows: dict[str, EvidenceItem] = {}
    for evidence_draft in narrative.evidence:
        job_id: uuid.UUID | None = None
        log_id: uuid.UUID | None = None
        step_id: uuid.UUID | None = None
        if evidence_draft.job_github_id is not None:
            job_ref = bundle.job_refs.get(evidence_draft.job_github_id)
            if job_ref is not None:
                job_id = job_ref[0]
                if evidence_draft.source_type is EvidenceSource.LOG:
                    log_id = job_ref[1]
            if evidence_draft.step_number is not None:
                step_id = bundle.step_refs.get(
                    (evidence_draft.job_github_id, evidence_draft.step_number)
                )
        row = EvidenceItem(
            investigation_report_id=report.id,
            source_type=evidence_draft.source_type,
            evidence_type=evidence_draft.evidence_type,
            workflow_job_id=job_id,
            workflow_step_id=step_id,
            workflow_log_id=log_id,
            line_start=evidence_draft.line_number,
            line_end=evidence_draft.line_number,
            message=evidence_draft.message,
            relevance=_decimal(evidence_draft.relevance),
        )
        db.add(row)
        evidence_rows[evidence_draft.key] = row

    hypothesis_rows: dict[int, RootCauseHypothesis] = {}
    for hypothesis_draft in narrative.hypotheses:
        hypothesis = RootCauseHypothesis(
            investigation_report_id=report.id,
            rank=hypothesis_draft.rank,
            category=hypothesis_draft.category,
            description=hypothesis_draft.description,
            confidence=_decimal(hypothesis_draft.confidence),
            uncertainty_note=hypothesis_draft.uncertainty_note,
            recommended_next_step=hypothesis_draft.recommended_next_step,
        )
        db.add(hypothesis)
        hypothesis_rows[hypothesis_draft.rank] = hypothesis
    db.flush()

    for hypothesis_draft in narrative.hypotheses:
        hypothesis = hypothesis_rows[hypothesis_draft.rank]
        for key, relationship in hypothesis_draft.evidence_links:
            evidence = evidence_rows.get(key)
            if evidence is None:  # pragma: no cover - defensive
                continue
            db.add(
                HypothesisEvidence(
                    hypothesis_id=hypothesis.id,
                    evidence_id=evidence.id,
                    link_type=relationship,
                )
            )
    db.flush()

    refreshed = get_report_for_run(db, run.id)
    if refreshed is None:  # pragma: no cover - defensive
        raise RuntimeError("Investigation report disappeared after flush")
    return refreshed


def classify_run(
    db: Session,
    *,
    storage: LogStorage,
    settings: Settings,
    run: WorkflowRun,
    force: bool = False,
    now: datetime | None = None,
) -> InvestigationReport:
    """Classify a workflow run synchronously and persist the report.

    Idempotent: an existing report produced by the current engine version is
    returned unless ``force`` is set. This is the bounded inline/manual path;
    background webhook work uses the Celery task path in
    ``app.services.investigation_jobs``.
    """
    existing_report = get_report_for_run(db, run.id)
    if (
        existing_report is not None
        and not force
        and existing_report.engine_version == ENGINE_VERSION
    ):
        record_investigation_outcome("inline", "existing")
        return existing_report

    current = now or _utcnow()
    job = db.scalar(
        select(InvestigationJob).where(InvestigationJob.workflow_run_id == run.id).with_for_update()
    )
    if job is None:
        job = InvestigationJob(
            workflow_run_id=run.id,
            status=InvestigationStatus.RUNNING,
            attempt=1,
            max_attempts=settings.investigation_max_attempts,
            failure_count=0,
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
        if not job.max_attempts:
            job.max_attempts = settings.investigation_max_attempts
        db.flush()

    report = persist_report(
        db,
        storage=storage,
        settings=settings,
        run=run,
        job=job,
        now=current,
    )

    job.status = InvestigationStatus.COMPLETED
    job.completed_at = current
    job.error_code = None
    job.error_message = None
    job.failure_count = 0
    job.task_id = None
    db.flush()
    record_investigation_outcome("inline", "completed")
    return report
