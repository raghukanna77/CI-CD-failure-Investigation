"""Deterministic historical comparison of a workflow run against baselines.

Pure logic only: snapshots are built by the service layer and compared without
any LLM or raw-log text. Details contain counts, job/step names, conclusions,
durations and signal kinds - never log excerpts.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.models.enums import ComparisonType

FAILED_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure", "cancelled"})
DURATION_ANOMALY_RATIO = 1.5
MAX_SUMMARY_JOBS = 20

COMPARISON_LABELS: dict[ComparisonType, str] = {
    ComparisonType.PREVIOUS_SUCCESS: "previous successful",
    ComparisonType.PREVIOUS_FAILURE: "previous failed",
    ComparisonType.SAME_BRANCH_SUCCESS: "same-branch successful",
}


@dataclass(frozen=True)
class JobSnapshot:
    name: str
    conclusion: str | None
    failed_steps: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunSnapshot:
    github_run_id: int
    conclusion: str | None
    head_branch: str | None
    duration_seconds: int | None
    jobs: tuple[JobSnapshot, ...] = ()
    signal_kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class ComparisonPlan:
    comparison_type: ComparisonType
    baseline_workflow_run_id: uuid.UUID | None
    baseline_github_run_id: int | None
    summary: str
    details: dict[str, Any]
    limitations: str | None


def _failed_job_names(snapshot: RunSnapshot) -> set[str]:
    return {job.name for job in snapshot.jobs if (job.conclusion or "") in FAILED_CONCLUSIONS}


def _job_names(snapshot: RunSnapshot) -> set[str]:
    return {job.name for job in snapshot.jobs}


def _failed_steps_by_job(snapshot: RunSnapshot) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for job in sorted(snapshot.jobs, key=lambda item: item.name):
        steps = sorted({step for step in job.failed_steps if step})
        if steps:
            result[job.name] = steps
    return result


def _signal_counts(snapshot: RunSnapshot) -> dict[str, int]:
    return dict(sorted(Counter(snapshot.signal_kinds).items()))


def _render_names(names: list[str]) -> str:
    shown = names[:MAX_SUMMARY_JOBS]
    rendered = ", ".join(shown)
    if len(names) > MAX_SUMMARY_JOBS:
        rendered += f", ... (+{len(names) - MAX_SUMMARY_JOBS} more)"
    return rendered


def compare_runs(
    target: RunSnapshot,
    baseline: RunSnapshot,
    comparison_type: ComparisonType,
    *,
    limitations: tuple[str, ...] = (),
) -> ComparisonPlan:
    """Compare target against one baseline deterministically."""
    target_failed = _failed_job_names(target)
    baseline_failed = _failed_job_names(baseline)
    target_names = _job_names(target)
    baseline_names = _job_names(baseline)

    newly_failing_jobs = sorted(target_failed - baseline_failed)
    newly_passing_jobs = sorted(baseline_failed - target_failed)
    new_jobs = sorted(target_names - baseline_names)
    removed_jobs = sorted(baseline_names - target_names)

    target_signal_counts = _signal_counts(target)
    baseline_signal_counts = _signal_counts(baseline)
    target_kinds = set(target_signal_counts)
    baseline_kinds = set(baseline_signal_counts)
    new_signal_kinds = sorted(target_kinds - baseline_kinds)
    resolved_signal_kinds = sorted(baseline_kinds - target_kinds)
    shared_signal_kinds = sorted(target_kinds & baseline_kinds)

    duration_delta: int | None = None
    duration_ratio: float | None = None
    duration_anomaly = False
    if target.duration_seconds is not None and baseline.duration_seconds is not None:
        duration_delta = target.duration_seconds - baseline.duration_seconds
        if baseline.duration_seconds > 0:
            duration_ratio = round(target.duration_seconds / baseline.duration_seconds, 2)
            duration_anomaly = (
                target.duration_seconds >= baseline.duration_seconds * DURATION_ANOMALY_RATIO
            )

    conclusion_changed = target.conclusion != baseline.conclusion
    failed_steps_target = _failed_steps_by_job(target)
    failed_steps_baseline = _failed_steps_by_job(baseline)

    details: dict[str, Any] = {
        "baseline_available": True,
        "comparison_type": comparison_type.value,
        "target": {
            "github_run_id": target.github_run_id,
            "conclusion": target.conclusion,
            "head_branch": target.head_branch,
            "duration_seconds": target.duration_seconds,
        },
        "baseline": {
            "github_run_id": baseline.github_run_id,
            "conclusion": baseline.conclusion,
            "head_branch": baseline.head_branch,
            "duration_seconds": baseline.duration_seconds,
        },
        "conclusion_changed": conclusion_changed,
        "newly_failing_jobs": newly_failing_jobs,
        "newly_passing_jobs": newly_passing_jobs,
        "new_jobs": new_jobs,
        "removed_jobs": removed_jobs,
        "failed_steps": {
            "target": failed_steps_target,
            "baseline": failed_steps_baseline,
        },
        "duration_delta_seconds": duration_delta,
        "duration_ratio": duration_ratio,
        "duration_anomaly": duration_anomaly,
        "target_signal_kinds": target_signal_counts,
        "baseline_signal_kinds": baseline_signal_counts,
        "new_signal_kinds": new_signal_kinds,
        "resolved_signal_kinds": resolved_signal_kinds,
        "shared_signal_kinds": shared_signal_kinds,
    }

    label = COMPARISON_LABELS[comparison_type]
    parts = [f"Compared with {label} run #{baseline.github_run_id}."]
    if conclusion_changed:
        parts.append(
            f"Conclusion changed from {baseline.conclusion or 'unknown'} "
            f"to {target.conclusion or 'unknown'}."
        )
    if newly_failing_jobs:
        parts.append(f"Newly failing jobs: {_render_names(newly_failing_jobs)}.")
    if newly_passing_jobs:
        parts.append(f"Jobs passing again: {_render_names(newly_passing_jobs)}.")
    if new_jobs:
        parts.append(f"New jobs: {_render_names(new_jobs)}.")
    if removed_jobs:
        parts.append(f"Removed jobs: {_render_names(removed_jobs)}.")
    if new_signal_kinds:
        parts.append(f"New failure signal kinds: {_render_names(new_signal_kinds)}.")
    if resolved_signal_kinds:
        parts.append(f"Resolved signal kinds: {_render_names(resolved_signal_kinds)}.")
    if duration_delta is not None:
        duration_text = f"Duration {target.duration_seconds}s vs {baseline.duration_seconds}s"
        if duration_ratio is not None:
            duration_text += f" ({duration_ratio:.2f}x)"
        if duration_anomaly:
            duration_text += " (duration anomaly)"
        parts.append(duration_text + ".")

    changed = bool(
        conclusion_changed
        or newly_failing_jobs
        or newly_passing_jobs
        or new_jobs
        or removed_jobs
        or new_signal_kinds
        or resolved_signal_kinds
        or duration_anomaly
        or (duration_delta is not None and duration_delta != 0)
    )
    if not changed:
        parts.append("No conclusion, job, signal or duration differences were detected.")

    limitation_text = " ".join(limitations) if limitations else None
    if limitation_text:
        parts.append(limitation_text)

    return ComparisonPlan(
        comparison_type=comparison_type,
        baseline_workflow_run_id=None,
        baseline_github_run_id=baseline.github_run_id,
        summary=" ".join(parts),
        details=details,
        limitations=limitation_text,
    )


def no_baseline_plan() -> ComparisonPlan:
    return ComparisonPlan(
        comparison_type=ComparisonType.PREVIOUS_SUCCESS,
        baseline_workflow_run_id=None,
        baseline_github_run_id=None,
        summary="No earlier completed run of this workflow was available for comparison.",
        details={"baseline_available": False},
        limitations=(
            "Historical comparison skipped: no earlier completed run of this workflow was found."
        ),
    )
