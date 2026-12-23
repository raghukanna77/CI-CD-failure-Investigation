"""Unit tests for deterministic evidence and root-cause hypotheses."""

from __future__ import annotations

from app.analysis.classification import (
    Classification,
    ClassificationEvidence,
    ClassificationResult,
    JobObservation,
    classify_failure,
)
from app.analysis.comparison import JobSnapshot, RunSnapshot, compare_runs
from app.analysis.hypotheses import (
    MAX_EVIDENCE_ITEMS,
    MAX_EVIDENCE_MESSAGE_CHARS,
    MAX_EVIDENCE_PER_CLASSIFICATION,
    MAX_FAILED_STEP_EVIDENCE,
    MAX_HYPOTHESES,
    FailedStep,
    build_investigation_narrative,
)
from app.models.enums import (
    ComparisonType,
    EvidenceSource,
    EvidenceType,
    FailureCategory,
    HypothesisRelationship,
)
from app.parsing.logs import parse_log


def _classify(
    text: str | None,
    *,
    job_name: str = "build",
    conclusion: str | None = "failure",
    job_github_id: int = 101,
    run_conclusion: str | None = "failure",
):
    return classify_failure(
        [
            JobObservation(
                job_github_id=job_github_id,
                job_name=job_name,
                conclusion=conclusion,
                parsed_log=parse_log(text) if text is not None else None,
            )
        ],
        run_conclusion=run_conclusion,
    )


def _duration_plan(
    *,
    anomaly: bool = True,
    comparison_type: ComparisonType = ComparisonType.PREVIOUS_SUCCESS,
):
    target = RunSnapshot(
        github_run_id=200,
        conclusion="failure",
        head_branch="main",
        duration_seconds=180,
        jobs=(JobSnapshot(name="test", conclusion="failure"),),
    )
    baseline = RunSnapshot(
        github_run_id=100,
        conclusion="success",
        head_branch="main",
        duration_seconds=60,
        jobs=(JobSnapshot(name="test", conclusion="success"),),
    )
    if not anomaly:
        target = RunSnapshot(
            github_run_id=200,
            conclusion="failure",
            head_branch="main",
            duration_seconds=60,
            jobs=target.jobs,
        )
    return compare_runs(target, baseline, comparison_type)


def test_unit_test_failure_builds_log_evidence_and_linked_hypothesis() -> None:
    result = _classify("FAILED tests/test_api.py::test_secret_value\n")

    narrative = build_investigation_narrative(result)

    assert len(narrative.evidence) == 1
    evidence = narrative.evidence[0]
    assert evidence.source_type == EvidenceSource.LOG
    assert evidence.evidence_type == EvidenceType.ERROR_MESSAGE
    assert evidence.line_number == 1
    assert evidence.job_github_id == 101
    assert evidence.message == "FAILED tests/test_api.py::test_secret_value"
    assert evidence.relevance == result.classifications[0].confidence

    assert len(narrative.hypotheses) == 1
    hypothesis = narrative.hypotheses[0]
    assert hypothesis.rank == 1
    assert hypothesis.category == FailureCategory.UNIT_TEST
    assert hypothesis.confidence == result.classifications[0].confidence
    assert "unit tests failed" in hypothesis.description
    assert "test_secret_value" not in hypothesis.description
    assert "FAILED" not in hypothesis.description
    assert hypothesis.recommended_next_step is not None
    assert "unit tests" in hypothesis.recommended_next_step
    assert hypothesis.uncertainty_note is not None
    assert "moderate" in hypothesis.uncertainty_note
    assert hypothesis.evidence_links == ((evidence.key, HypothesisRelationship.SUPPORTS),)


def test_unknown_no_logs_hypothesis_is_honest() -> None:
    result = classify_failure([], run_conclusion="failure")

    narrative = build_investigation_narrative(result)

    assert narrative.evidence == ()
    assert len(narrative.hypotheses) == 1
    hypothesis = narrative.hypotheses[0]
    assert hypothesis.rank == 1
    assert hypothesis.category == FailureCategory.UNKNOWN
    assert hypothesis.confidence == result.overall_confidence
    assert "No deterministic root cause" in hypothesis.description
    assert "No stored logs were available" in hypothesis.description
    assert hypothesis.recommended_next_step is not None
    assert "Collect complete job logs" in hypothesis.recommended_next_step
    assert hypothesis.uncertainty_note is not None
    assert "Confidence is low" in hypothesis.uncertainty_note
    assert hypothesis.evidence_links == ()


def test_missing_logs_limitation_becomes_uncertainty_note() -> None:
    result = _classify(None)

    narrative = build_investigation_narrative(result)

    assert narrative.evidence == ()
    hypothesis = narrative.hypotheses[0]
    assert hypothesis.category == FailureCategory.UNKNOWN
    assert hypothesis.uncertainty_note is not None
    assert "No stored log was available for 1 job(s)." in hypothesis.uncertainty_note
    assert "Confidence is low" in hypothesis.uncertainty_note


def test_metadata_timeout_without_log_produces_metadata_evidence() -> None:
    result = _classify(None, job_name="test", conclusion="timed_out")

    narrative = build_investigation_narrative(result)

    assert len(narrative.evidence) == 1
    evidence = narrative.evidence[0]
    assert evidence.source_type == EvidenceSource.METADATA
    assert evidence.evidence_type == EvidenceType.OTHER
    assert evidence.line_number is None
    assert evidence.message == "Job 'test' conclusion was timed_out."
    hypothesis = narrative.hypotheses[0]
    assert hypothesis.category == FailureCategory.TIMEOUT
    assert hypothesis.evidence_links == ((evidence.key, HypothesisRelationship.SUPPORTS),)


def test_cancelled_metadata_produces_unknown_hypothesis_with_evidence() -> None:
    result = _classify(None, job_name="test", conclusion="cancelled")

    narrative = build_investigation_narrative(result)

    evidence = narrative.evidence[0]
    assert evidence.source_type == EvidenceSource.METADATA
    assert evidence.message == "Job 'test' conclusion was cancelled."
    hypothesis = narrative.hypotheses[0]
    assert hypothesis.category == FailureCategory.UNKNOWN
    assert hypothesis.evidence_links == ((evidence.key, HypothesisRelationship.SUPPORTS),)


def test_stack_trace_evidence_type_is_preserved() -> None:
    result = _classify("Traceback (most recent call last):\nValueError: bad value\n")

    narrative = build_investigation_narrative(result)

    assert narrative.evidence
    assert {item.evidence_type for item in narrative.evidence} == {EvidenceType.STACK_TRACE}
    hypothesis = narrative.hypotheses[0]
    assert hypothesis.category == FailureCategory.UNKNOWN
    assert len(hypothesis.evidence_links) == len(narrative.evidence)


def test_failed_steps_add_metadata_evidence_and_link_to_matching_hypothesis() -> None:
    result = _classify("FAILED tests/test_api.py::test_one\n", job_github_id=101)
    failed_steps = [
        FailedStep(
            job_github_id=101,
            job_name="test",
            step_number=3,
            step_name="Run tests",
            conclusion="failure",
        ),
        FailedStep(
            job_github_id=202,
            job_name="other",
            step_number=1,
            step_name="Other step",
            conclusion="failure",
        ),
    ]

    narrative = build_investigation_narrative(result, failed_steps=failed_steps)

    failed_step_evidence = [
        item for item in narrative.evidence if item.evidence_type == EvidenceType.FAILED_STEP
    ]
    assert len(failed_step_evidence) == 2
    assert {item.job_github_id for item in failed_step_evidence} == {101, 202}
    assert all(item.source_type == EvidenceSource.METADATA for item in failed_step_evidence)
    assert all(item.relevance == 0.5 for item in failed_step_evidence)
    assert any(
        item.message == "Job 'test' step 3 'Run tests' concluded with 'failure'."
        for item in failed_step_evidence
    )
    hypothesis = narrative.hypotheses[0]
    assert hypothesis.category == FailureCategory.UNIT_TEST
    linked_keys = {key for key, _relationship in hypothesis.evidence_links}
    matching = next(item for item in failed_step_evidence if item.job_github_id == 101)
    unrelated = next(item for item in failed_step_evidence if item.job_github_id == 202)
    assert matching.key in linked_keys
    assert unrelated.key not in linked_keys
    assert len(hypothesis.evidence_links) == 2


def test_unknown_hypothesis_links_all_evidence() -> None:
    result = _classify("Process completed with exit code 1.\n", job_github_id=101)
    failed_steps = [
        FailedStep(
            job_github_id=101,
            job_name="test",
            step_number=1,
            step_name="Run",
            conclusion="failure",
        )
    ]

    narrative = build_investigation_narrative(result, failed_steps=failed_steps)

    hypothesis = narrative.hypotheses[0]
    assert hypothesis.category == FailureCategory.UNKNOWN
    linked_keys = {key for key, _relationship in hypothesis.evidence_links}
    assert linked_keys == {item.key for item in narrative.evidence}
    assert len(linked_keys) == 2


def test_duration_anomaly_evidence_links_to_timeout_hypothesis() -> None:
    result = _classify("The operation timed out after 300 seconds\n")
    plan = _duration_plan(anomaly=True)

    narrative = build_investigation_narrative(result, comparisons=(plan,))

    comparison_evidence = [
        item for item in narrative.evidence if item.source_type == EvidenceSource.COMPARISON
    ]
    assert len(comparison_evidence) == 1
    evidence = comparison_evidence[0]
    assert evidence.evidence_type == EvidenceType.DURATION_ANOMALY
    assert evidence.relevance == 0.6
    assert "180s" in evidence.message
    assert "3.00x" in evidence.message
    assert "previous successful baseline run #100" in evidence.message
    hypothesis = narrative.hypotheses[0]
    assert hypothesis.category == FailureCategory.TIMEOUT
    linked_keys = {key for key, _relationship in hypothesis.evidence_links}
    assert evidence.key in linked_keys
    assert len(linked_keys) == 2


def test_duration_anomaly_evidence_is_not_linked_to_unrelated_hypothesis() -> None:
    result = _classify("FAILED tests/test_api.py::test_one\n")
    plan = _duration_plan(anomaly=True)

    narrative = build_investigation_narrative(result, comparisons=(plan,))

    comparison_evidence = [
        item for item in narrative.evidence if item.source_type == EvidenceSource.COMPARISON
    ]
    assert len(comparison_evidence) == 1
    hypothesis = narrative.hypotheses[0]
    assert hypothesis.category == FailureCategory.UNIT_TEST
    linked_keys = {key for key, _relationship in hypothesis.evidence_links}
    assert comparison_evidence[0].key not in linked_keys


def test_comparison_without_duration_anomaly_adds_no_evidence() -> None:
    result = _classify("The operation timed out after 300 seconds\n")
    plan = _duration_plan(anomaly=False)

    narrative = build_investigation_narrative(result, comparisons=(plan,))

    assert all(item.source_type != EvidenceSource.COMPARISON for item in narrative.evidence)


def test_evidence_messages_are_bounded_and_control_characters_removed() -> None:
    result = ClassificationResult(
        primary_category=FailureCategory.UNIT_TEST,
        overall_confidence=0.7,
        summary="test",
        classifications=(
            Classification(
                category=FailureCategory.UNIT_TEST,
                confidence=0.7,
                rule_id="failure.unit_test.assertion.v1",
                explanation="test",
                evidence=(
                    ClassificationEvidence(
                        kind="test_failure",
                        job_github_id=101,
                        job_name="test",
                        line_number=1,
                        section=None,
                        excerpt="FAILED " + ("x" * 1000) + "\x00\x1b[31m",
                    ),
                ),
            ),
        ),
        logs_considered=1,
        jobs_without_logs=0,
        limitations=(),
    )
    failed_steps = [
        FailedStep(
            job_github_id=101,
            job_name="bad\nname\x00\x1b[31m",
            step_number=1,
            step_name="step\tname\x07",
            conclusion="failure",
        )
    ]

    narrative = build_investigation_narrative(result, failed_steps=failed_steps)

    for item in narrative.evidence:
        assert len(item.message) <= MAX_EVIDENCE_MESSAGE_CHARS
        assert "\x00" not in item.message
        assert "\x1b" not in item.message
        assert "\x07" not in item.message
    log_evidence = next(
        item for item in narrative.evidence if item.source_type == EvidenceSource.LOG
    )
    assert len(log_evidence.message) == MAX_EVIDENCE_MESSAGE_CHARS
    assert log_evidence.message.endswith("...")


def test_evidence_and_hypotheses_are_capped() -> None:
    lines: list[str] = []
    for index in range(25):
        lines.append(f"FAILED tests/test_api.py::test_{index}")
        lines.append("The operation timed out after 300 seconds")
        lines.append("connect ECONNREFUSED 127.0.0.1:5432")
        lines.append("fatal: Authentication failed for 'https://github.com/acme/repo'")
        lines.append("JavaScript heap out of memory")
    result = _classify("\n".join(lines) + "\n")
    failed_steps = [
        FailedStep(
            job_github_id=101,
            job_name="test",
            step_number=index,
            step_name=f"step {index}",
            conclusion="failure",
        )
        for index in range(1, 30)
    ]

    narrative = build_investigation_narrative(result, failed_steps=failed_steps)

    assert len(result.classifications) == MAX_HYPOTHESES
    assert len(narrative.hypotheses) <= MAX_HYPOTHESES
    assert len(narrative.evidence) == MAX_EVIDENCE_ITEMS
    assert (
        sum(
            1
            for item in narrative.evidence
            if item.source_type == EvidenceSource.LOG and item.job_github_id == 101
        )
        <= 5 * MAX_EVIDENCE_PER_CLASSIFICATION
    )
    failed_step_count = sum(
        1 for item in narrative.evidence if item.evidence_type == EvidenceType.FAILED_STEP
    )
    assert failed_step_count <= MAX_FAILED_STEP_EVIDENCE
    evidence_keys = {item.key for item in narrative.evidence}
    for hypothesis in narrative.hypotheses:
        assert len(hypothesis.evidence_links) <= MAX_EVIDENCE_PER_CLASSIFICATION + 25
        for key, _relationship in hypothesis.evidence_links:
            assert key in evidence_keys


def test_narrative_is_deterministic() -> None:
    result = _classify("FAILED tests/test_api.py::test_one\n", job_github_id=101)
    failed_steps = [
        FailedStep(
            job_github_id=101,
            job_name="test",
            step_number=1,
            step_name="Run tests",
            conclusion="failure",
        )
    ]
    plan = _duration_plan(anomaly=True)

    first = build_investigation_narrative(result, comparisons=(plan,), failed_steps=failed_steps)
    second = build_investigation_narrative(result, comparisons=(plan,), failed_steps=failed_steps)

    assert first == second
