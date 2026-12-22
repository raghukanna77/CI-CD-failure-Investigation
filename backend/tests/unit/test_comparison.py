"""Unit tests for deterministic historical comparison logic."""

from __future__ import annotations

from app.analysis.comparison import (
    JobSnapshot,
    RunSnapshot,
    compare_runs,
    no_baseline_plan,
)
from app.models.enums import ComparisonType


def _snapshot(
    *,
    github_run_id: int,
    conclusion: str | None = "failure",
    head_branch: str | None = "main",
    duration_seconds: int | None = 60,
    jobs: tuple[JobSnapshot, ...] = (),
    signal_kinds: tuple[str, ...] = (),
) -> RunSnapshot:
    return RunSnapshot(
        github_run_id=github_run_id,
        conclusion=conclusion,
        head_branch=head_branch,
        duration_seconds=duration_seconds,
        jobs=jobs,
        signal_kinds=signal_kinds,
    )


def test_identical_runs_report_no_differences() -> None:
    jobs = (
        JobSnapshot(name="build", conclusion="success"),
        JobSnapshot(name="test", conclusion="failure", failed_steps=("Run tests",)),
    )
    target = _snapshot(github_run_id=200, jobs=jobs, signal_kinds=("test_failure",))
    baseline = _snapshot(
        github_run_id=100,
        conclusion="failure",
        jobs=jobs,
        signal_kinds=("test_failure",),
    )

    plan = compare_runs(target, baseline, ComparisonType.PREVIOUS_FAILURE)

    assert plan.comparison_type == ComparisonType.PREVIOUS_FAILURE
    assert plan.baseline_github_run_id == 100
    assert plan.baseline_workflow_run_id is None
    assert plan.limitations is None
    assert "No conclusion, job, signal or duration differences were detected." in plan.summary
    details = plan.details
    assert details["conclusion_changed"] is False
    assert details["newly_failing_jobs"] == []
    assert details["newly_passing_jobs"] == []
    assert details["new_jobs"] == []
    assert details["removed_jobs"] == []
    assert details["duration_delta_seconds"] == 0
    assert details["duration_ratio"] == 1.0
    assert details["duration_anomaly"] is False
    assert details["new_signal_kinds"] == []
    assert details["resolved_signal_kinds"] == []
    assert details["shared_signal_kinds"] == ["test_failure"]


def test_previous_success_detects_new_failures_signals_and_duration_anomaly() -> None:
    target = _snapshot(
        github_run_id=200,
        conclusion="failure",
        duration_seconds=180,
        jobs=(
            JobSnapshot(name="build", conclusion="success"),
            JobSnapshot(name="test", conclusion="failure", failed_steps=("Run tests",)),
        ),
        signal_kinds=("test_failure", "exit_code", "test_failure"),
    )
    baseline = _snapshot(
        github_run_id=100,
        conclusion="success",
        duration_seconds=60,
        jobs=(
            JobSnapshot(name="build", conclusion="success"),
            JobSnapshot(name="test", conclusion="success"),
        ),
        signal_kinds=("test_failure",),
    )

    plan = compare_runs(target, baseline, ComparisonType.PREVIOUS_SUCCESS)

    assert "Compared with previous successful run #100." in plan.summary
    assert "Conclusion changed from success to failure." in plan.summary
    assert "Newly failing jobs: test." in plan.summary
    assert "New failure signal kinds: exit_code." in plan.summary
    assert "Duration 180s vs 60s (3.00x) (duration anomaly)." in plan.summary
    details = plan.details
    assert details["newly_failing_jobs"] == ["test"]
    assert details["duration_delta_seconds"] == 120
    assert details["duration_ratio"] == 3.0
    assert details["duration_anomaly"] is True
    assert details["target_signal_kinds"] == {"exit_code": 1, "test_failure": 2}
    assert details["baseline_signal_kinds"] == {"test_failure": 1}
    assert details["new_signal_kinds"] == ["exit_code"]
    assert details["resolved_signal_kinds"] == []
    assert details["shared_signal_kinds"] == ["test_failure"]
    assert details["failed_steps"] == {
        "target": {"test": ["Run tests"]},
        "baseline": {},
    }


def test_recovered_jobs_and_new_removed_jobs_are_detected() -> None:
    target = _snapshot(
        github_run_id=200,
        conclusion="success",
        duration_seconds=None,
        jobs=(
            JobSnapshot(name="test", conclusion="success"),
            JobSnapshot(name="lint", conclusion="success"),
        ),
        signal_kinds=("lint_error",),
    )
    baseline = _snapshot(
        github_run_id=100,
        conclusion="failure",
        duration_seconds=None,
        jobs=(
            JobSnapshot(name="test", conclusion="failure"),
            JobSnapshot(name="legacy", conclusion="failure"),
        ),
        signal_kinds=("test_failure", "lint_error"),
    )

    plan = compare_runs(target, baseline, ComparisonType.SAME_BRANCH_SUCCESS)

    assert "Compared with same-branch successful run #100." in plan.summary
    assert "Jobs passing again: legacy, test." in plan.summary
    assert "New jobs: lint." in plan.summary
    assert "Removed jobs: legacy." in plan.summary
    assert "Resolved signal kinds: test_failure." in plan.summary
    details = plan.details
    assert details["newly_failing_jobs"] == []
    assert details["newly_passing_jobs"] == ["legacy", "test"]
    assert details["new_jobs"] == ["lint"]
    assert details["removed_jobs"] == ["legacy"]
    assert details["new_signal_kinds"] == []
    assert details["resolved_signal_kinds"] == ["test_failure"]
    assert details["shared_signal_kinds"] == ["lint_error"]
    assert details["duration_delta_seconds"] is None
    assert details["duration_ratio"] is None
    assert details["duration_anomaly"] is False


def test_duration_ratio_is_none_when_baseline_is_zero() -> None:
    target = _snapshot(github_run_id=200, duration_seconds=30)
    baseline = _snapshot(github_run_id=100, duration_seconds=0)

    plan = compare_runs(target, baseline, ComparisonType.PREVIOUS_FAILURE)

    assert plan.details["duration_delta_seconds"] == 30
    assert plan.details["duration_ratio"] is None
    assert plan.details["duration_anomaly"] is False
    assert "Duration 30s vs 0s." in plan.summary
    assert "(duration anomaly)" not in plan.summary


def test_limitations_are_appended_to_summary_and_stored() -> None:
    target = _snapshot(github_run_id=200)
    baseline = _snapshot(github_run_id=100, conclusion="failure")

    plan = compare_runs(
        target,
        baseline,
        ComparisonType.PREVIOUS_FAILURE,
        limitations=(
            "Target run has no stored logs; signal comparison is limited.",
            "Baseline run has no stored logs; signal comparison is limited.",
        ),
    )

    assert plan.limitations is not None
    assert "Target run has no stored logs" in plan.limitations
    assert "Baseline run has no stored logs" in plan.limitations
    assert plan.summary.endswith(plan.limitations)


def test_long_job_lists_are_rendered_with_a_bound() -> None:
    target = _snapshot(
        github_run_id=200,
        jobs=tuple(
            JobSnapshot(name=f"job-{index:02d}", conclusion="failure") for index in range(25)
        ),
    )
    baseline = _snapshot(github_run_id=100, conclusion="success", jobs=())

    plan = compare_runs(target, baseline, ComparisonType.PREVIOUS_SUCCESS)

    assert "... (+5 more)" in plan.summary
    assert len(plan.details["newly_failing_jobs"]) == 25


def test_no_baseline_plan_is_explicit() -> None:
    plan = no_baseline_plan()

    assert plan.comparison_type == ComparisonType.PREVIOUS_SUCCESS
    assert plan.baseline_workflow_run_id is None
    assert plan.baseline_github_run_id is None
    assert plan.details == {"baseline_available": False}
    assert "No earlier completed run" in plan.summary
    assert plan.limitations is not None
    assert "Historical comparison skipped" in plan.limitations


def test_compare_runs_is_deterministic() -> None:
    target = _snapshot(
        github_run_id=200,
        jobs=(JobSnapshot(name="test", conclusion="failure"),),
        signal_kinds=("test_failure", "timeout"),
    )
    baseline = _snapshot(
        github_run_id=100,
        conclusion="success",
        jobs=(JobSnapshot(name="test", conclusion="success"),),
        signal_kinds=("test_failure",),
    )

    first = compare_runs(target, baseline, ComparisonType.PREVIOUS_SUCCESS)
    second = compare_runs(target, baseline, ComparisonType.PREVIOUS_SUCCESS)

    assert first == second
