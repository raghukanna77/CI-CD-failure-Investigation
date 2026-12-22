"""Historical baseline selection and comparison persistence plans.

Baselines are selected deterministically from earlier completed runs of the
same workflow in the same repository:

* ``previous_success`` - most recent earlier successful run (any branch);
* ``previous_failure`` - most recent earlier failed run (any branch);
* ``same_branch_success`` - most recent earlier successful run on the target's
  branch, only when it differs from ``previous_success`` (the schema allows one
  comparison per baseline run per report).

Queries are bounded (one baseline per type, at most 50 jobs per run and 20
baseline logs parsed) and only use already-redacted stored logs.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.analysis.classification import JobObservation
from app.analysis.comparison import (
    FAILED_CONCLUSIONS,
    ComparisonPlan,
    JobSnapshot,
    RunSnapshot,
    compare_runs,
    no_baseline_plan,
)
from app.core.config import Settings
from app.core.exceptions import LogExpiredError, LogStorageError
from app.models.enums import ComparisonType
from app.models.workflow import WorkflowJob, WorkflowRun
from app.repositories.workflows import list_jobs_for_run_with_steps
from app.services.workflow_logs import parse_stored_log
from app.storage.logs import LogStorage

MAX_COMPARISON_JOBS = 50
MAX_BASELINE_LOG_JOBS = 20


def _workflow_conditions(target: WorkflowRun) -> list | None:
    conditions: list = [
        WorkflowRun.repository_id == target.repository_id,
        WorkflowRun.id != target.id,
        WorkflowRun.conclusion.is_not(None),
    ]
    if target.workflow_id is not None:
        conditions.append(WorkflowRun.workflow_id == target.workflow_id)
    elif target.workflow_name is not None:
        conditions.append(WorkflowRun.workflow_name == target.workflow_name)
    else:
        return None
    if target.created_at is not None:
        conditions.append(
            or_(
                WorkflowRun.created_at < target.created_at,
                and_(
                    WorkflowRun.created_at == target.created_at,
                    WorkflowRun.github_run_id < target.github_run_id,
                ),
            )
        )
    else:
        conditions.append(WorkflowRun.github_run_id < target.github_run_id)
    return conditions


def _latest_baseline(
    db: Session,
    target: WorkflowRun,
    *,
    success: bool,
    branch: str | None = None,
) -> WorkflowRun | None:
    conditions = _workflow_conditions(target)
    if conditions is None:
        return None
    if success:
        conditions.append(WorkflowRun.conclusion == "success")
    else:
        conditions.append(WorkflowRun.conclusion.in_(sorted(FAILED_CONCLUSIONS)))
    if branch is not None:
        conditions.append(WorkflowRun.head_branch == branch)
    statement = (
        select(WorkflowRun)
        .where(*conditions)
        .order_by(
            WorkflowRun.created_at.desc(),
            WorkflowRun.github_run_id.desc(),
            WorkflowRun.run_attempt.desc(),
        )
        .limit(1)
    )
    return db.scalar(statement)


def _job_snapshot(job: WorkflowJob) -> JobSnapshot:
    failed_steps = tuple(
        sorted(step.name for step in job.steps if (step.conclusion or "") in FAILED_CONCLUSIONS)
    )
    return JobSnapshot(
        name=job.name,
        conclusion=job.conclusion,
        failed_steps=failed_steps,
    )


def _snapshot(
    run: WorkflowRun,
    jobs: list[WorkflowJob],
    signal_kinds: list[str],
) -> RunSnapshot:
    return RunSnapshot(
        github_run_id=run.github_run_id,
        conclusion=run.conclusion,
        head_branch=run.head_branch,
        duration_seconds=run.duration_seconds,
        jobs=tuple(_job_snapshot(job) for job in jobs),
        signal_kinds=tuple(signal_kinds),
    )


def _target_limitations(target_observations: list[JobObservation]) -> list[str]:
    parsed = [
        observation.parsed_log
        for observation in target_observations
        if observation.parsed_log is not None
    ]
    limitations: list[str] = []
    if not parsed:
        limitations.append("Target run has no stored logs; signal comparison is limited.")
    elif any(item.truncated for item in parsed):
        limitations.append("Target log was truncated; signal comparison may be incomplete.")
    return limitations


def _baseline_snapshot(
    db: Session,
    *,
    storage: LogStorage,
    settings: Settings,
    run: WorkflowRun,
    now: datetime,
) -> tuple[RunSnapshot, list[str]]:
    jobs = list_jobs_for_run_with_steps(db, run.id, limit=MAX_COMPARISON_JOBS)
    limitations: list[str] = []
    signal_kinds: list[str] = []
    parsed_logs = 0
    expired = 0
    unreadable = 0
    truncated = False
    skipped_for_limit = 0

    for job in jobs:
        if job.log is None:
            continue
        if parsed_logs >= MAX_BASELINE_LOG_JOBS:
            skipped_for_limit += 1
            continue
        try:
            parsed = parse_stored_log(storage=storage, settings=settings, log=job.log, now=now)
        except LogExpiredError:
            expired += 1
            continue
        except LogStorageError:
            unreadable += 1
            continue
        parsed_logs += 1
        signal_kinds.extend(signal.kind for signal in parsed.signals)
        if parsed.truncated:
            truncated = True

    if parsed_logs == 0 and expired == 0 and unreadable == 0:
        limitations.append("Baseline run has no stored logs; signal comparison is limited.")
    if expired:
        limitations.append(f"{expired} baseline stored log(s) had expired and were not parsed.")
    if unreadable:
        limitations.append(f"{unreadable} baseline stored log(s) could not be read.")
    if truncated:
        limitations.append("Baseline log was truncated; signal comparison may be incomplete.")
    if skipped_for_limit:
        limitations.append(f"Only the first {MAX_BASELINE_LOG_JOBS} baseline job logs were parsed.")
    return _snapshot(run, jobs, signal_kinds), limitations


def _target_signal_kinds(target_observations: list[JobObservation]) -> list[str]:
    kinds: list[str] = []
    for observation in target_observations:
        if observation.parsed_log is None:
            continue
        kinds.extend(signal.kind for signal in observation.parsed_log.signals)
    return kinds


def build_historical_comparisons(
    db: Session,
    *,
    storage: LogStorage,
    settings: Settings,
    run: WorkflowRun,
    target_observations: list[JobObservation],
    now: datetime | None = None,
) -> list[ComparisonPlan]:
    """Return deterministic comparison plans for the target run."""
    current = now or datetime.now(UTC)
    target_jobs = list_jobs_for_run_with_steps(db, run.id, limit=MAX_COMPARISON_JOBS)
    target_snapshot = _snapshot(run, target_jobs, _target_signal_kinds(target_observations))
    target_limitations = _target_limitations(target_observations)

    selected: list[tuple[ComparisonType, WorkflowRun]] = []
    previous_success = _latest_baseline(db, run, success=True)
    if previous_success is not None:
        selected.append((ComparisonType.PREVIOUS_SUCCESS, previous_success))
    previous_failure = _latest_baseline(db, run, success=False)
    if previous_failure is not None:
        selected.append((ComparisonType.PREVIOUS_FAILURE, previous_failure))
    if run.head_branch:
        same_branch_success = _latest_baseline(db, run, success=True, branch=run.head_branch)
        if same_branch_success is not None and (
            previous_success is None or same_branch_success.id != previous_success.id
        ):
            selected.append((ComparisonType.SAME_BRANCH_SUCCESS, same_branch_success))

    if not selected:
        return [no_baseline_plan()]

    plans: list[ComparisonPlan] = []
    for comparison_type, baseline in selected:
        baseline_snapshot, baseline_limitations = _baseline_snapshot(
            db,
            storage=storage,
            settings=settings,
            run=baseline,
            now=current,
        )
        plan = compare_runs(
            target_snapshot,
            baseline_snapshot,
            comparison_type,
            limitations=tuple(target_limitations + baseline_limitations),
        )
        plans.append(
            ComparisonPlan(
                comparison_type=plan.comparison_type,
                baseline_workflow_run_id=baseline.id,
                baseline_github_run_id=plan.baseline_github_run_id,
                summary=plan.summary,
                details=plan.details,
                limitations=plan.limitations,
            )
        )
    return plans
