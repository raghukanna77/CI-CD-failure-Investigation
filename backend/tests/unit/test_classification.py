"""Unit tests for deterministic failure classification."""

from __future__ import annotations

import pytest

from app.analysis.classification import (
    CLASSIFICATION_ENGINE_VERSION,
    JobObservation,
    classify_failure,
)
from app.models.enums import FailureCategory
from app.parsing.logs import parse_log


def _classify(
    text: str,
    *,
    job_name: str = "build",
    conclusion: str | None = "failure",
    job_github_id: int = 101,
    run_conclusion: str | None = "failure",
    max_lines: int = 200_000,
    max_signals: int = 500,
):
    parsed = parse_log(text, max_lines=max_lines, max_signals=max_signals)
    return classify_failure(
        [
            JobObservation(
                job_github_id=job_github_id,
                job_name=job_name,
                conclusion=conclusion,
                parsed_log=parsed,
            )
        ],
        run_conclusion=run_conclusion,
    )


def _job(
    text: str | None,
    *,
    job_name: str = "build",
    conclusion: str | None = "failure",
    job_github_id: int = 101,
) -> JobObservation:
    return JobObservation(
        job_github_id=job_github_id,
        job_name=job_name,
        conclusion=conclusion,
        parsed_log=parse_log(text) if text is not None else None,
    )


@pytest.mark.parametrize(
    ("text", "expected_category"),
    [
        ("No matching distribution found for foo\n", FailureCategory.DEPENDENCY_INSTALLATION),
        (
            "src/app.ts(10,5): error TS2322: Type 'string' is not assignable\n",
            FailureCategory.COMPILATION,
        ),
        ("compilation failed\n", FailureCategory.COMPILATION),
        ("FAILED tests/test_api.py::test_health\n", FailureCategory.UNIT_TEST),
        (
            "FAILED tests/integration/test_api.py::test_flow\n",
            FailureCategory.INTEGRATION_TEST,
        ),
        ("app/main.py:10:5: E501 Line too long\n", FailureCategory.LINTING),
        ("ruff check failed with 2 errors\n", FailureCategory.LINTING),
        (
            "ERROR: failed to solve: process did not complete successfully\n",
            FailureCategory.BUILD_CONFIGURATION,
        ),
        ("BUILD FAILED in 3s\n", FailureCategory.BUILD_CONFIGURATION),
        ("make: *** [Makefile:10: build] Error 2\n", FailureCategory.BUILD_CONFIGURATION),
        ("bash: pytest: command not found\n", FailureCategory.ENVIRONMENT_CONFIGURATION),
        ("connect ECONNREFUSED 127.0.0.1:5432\n", FailureCategory.NETWORK),
        (
            "fatal: Authentication failed for 'https://github.com/acme/repo'\n",
            FailureCategory.AUTHENTICATION,
        ),
        ("Process completed with exit code 137.\n", FailureCategory.RESOURCE_EXHAUSTION),
        ("JavaScript heap out of memory\n", FailureCategory.RESOURCE_EXHAUSTION),
        ("The operation timed out after 300 seconds\n", FailureCategory.TIMEOUT),
    ],
)
def test_each_failure_category_is_classified(text: str, expected_category: FailureCategory) -> None:
    result = _classify(text)

    assert result.primary_category == expected_category
    assert result.classifications[0].category == expected_category
    assert result.classifications[0].rule_id.startswith("failure.")
    assert result.classifications[0].rule_id.endswith(".v1")
    assert 0 < result.overall_confidence <= 0.95
    assert result.logs_considered == 1
    assert result.jobs_without_logs == 0


def test_classification_result_is_deterministic() -> None:
    text = (
        "FAILED tests/test_a.py::test_one\n"
        "FAILED tests/test_b.py::test_two\n"
        "##[error]Process completed with exit code 1.\n"
    )
    first = _classify(text)
    second = _classify(text)

    assert first == second
    assert first.classifications == second.classifications
    assert first.overall_confidence == second.overall_confidence
    assert CLASSIFICATION_ENGINE_VERSION == "1"


@pytest.mark.parametrize(
    ("text", "expected_rule"),
    [
        ("", "failure.unknown.no_signals.v1"),
        ("Process completed with exit code 1.\n", "failure.unknown.generic_only.v1"),
        (
            "##[error]Process completed with exit code 2.\n",
            "failure.unknown.generic_only.v1",
        ),
        ("The operation was canceled.\n", "failure.unknown.cancelled.v1"),
        (
            "Traceback (most recent call last):\nValueError: bad value\n",
            "failure.unknown.exception_only.v1",
        ),
    ],
)
def test_ambiguous_or_generic_logs_are_unknown_with_low_confidence(
    text: str, expected_rule: str
) -> None:
    result = _classify(text)

    assert result.primary_category == FailureCategory.UNKNOWN
    assert result.classifications[0].rule_id == expected_rule
    assert result.overall_confidence <= 0.3
    assert len(result.classifications) == 1


def test_no_logs_and_no_jobs_is_unknown_no_logs() -> None:
    result = classify_failure([], run_conclusion="failure")

    assert result.primary_category == FailureCategory.UNKNOWN
    assert result.classifications[0].rule_id == "failure.unknown.no_logs.v1"
    assert result.overall_confidence <= 0.1
    assert result.logs_considered == 0
    assert result.jobs_without_logs == 0


def test_missing_logs_with_jobs_is_unknown_insufficient_evidence() -> None:
    result = classify_failure(
        [JobObservation(job_github_id=1, job_name="build", conclusion="failure", parsed_log=None)],
        run_conclusion="failure",
    )

    assert result.primary_category == FailureCategory.UNKNOWN
    assert result.jobs_without_logs == 1
    assert "No stored log was available for 1 job(s)." in result.summary
    assert "No stored log was available for 1 job(s)." in result.limitations


def test_precedence_prefers_timeout_and_resource_exhaustion_over_test_failure() -> None:
    timeout = _classify(
        "The operation timed out after 300 seconds\nFAILED tests/test_api.py::test_slow\n"
    )
    oom = _classify("JavaScript heap out of memory\nFAILED tests/test_api.py::test_memory\n")

    assert timeout.primary_category == FailureCategory.TIMEOUT
    assert {item.category for item in timeout.classifications} == {
        FailureCategory.TIMEOUT,
        FailureCategory.UNIT_TEST,
    }
    assert oom.primary_category == FailureCategory.RESOURCE_EXHAUSTION
    assert {item.category for item in oom.classifications} == {
        FailureCategory.RESOURCE_EXHAUSTION,
        FailureCategory.UNIT_TEST,
    }


def test_dependency_error_on_same_line_suppresses_generic_build_error() -> None:
    result = _classify("npm ERR! 404 Not Found\n")

    assert result.primary_category == FailureCategory.DEPENDENCY_INSTALLATION
    assert [item.category for item in result.classifications] == [
        FailureCategory.DEPENDENCY_INSTALLATION
    ]


def test_lint_error_on_same_line_suppresses_generic_build_error() -> None:
    result = _classify("mypy failed with error: incompatible type\n")

    assert result.primary_category == FailureCategory.LINTING
    assert [item.category for item in result.classifications] == [FailureCategory.LINTING]


def test_integration_detection_uses_job_name_and_section() -> None:
    by_job_name = _classify("FAILED tests/test_api.py::test_flow\n", job_name="integration-tests")
    by_section = _classify(
        "##[group]E2E suite\nFAILED tests/test_api.py::test_flow\n##[endgroup]\n"
    )

    assert by_job_name.primary_category == FailureCategory.INTEGRATION_TEST
    assert by_section.primary_category == FailureCategory.INTEGRATION_TEST


def test_multiple_jobs_and_signals_increase_confidence_but_stay_bounded() -> None:
    single = classify_failure([_job("FAILED tests/test_a.py::test_one\n")])
    multiple = classify_failure(
        [
            _job("FAILED tests/test_a.py::test_one\n", job_github_id=1),
            _job(
                "FAILED tests/test_b.py::test_two\nFAILED tests/test_c.py::test_three\n",
                job_github_id=2,
            ),
        ]
    )

    assert single.primary_category == FailureCategory.UNIT_TEST
    assert multiple.primary_category == FailureCategory.UNIT_TEST
    assert multiple.overall_confidence > single.overall_confidence
    assert multiple.overall_confidence <= 0.95
    assert len(multiple.classifications[0].evidence) == 3
    assert {item.job_github_id for item in multiple.classifications[0].evidence} == {1, 2}


def test_classifications_are_sorted_by_confidence_then_priority() -> None:
    result = _classify(
        "FAILED tests/test_api.py::test_one\n"
        "connect ECONNREFUSED 127.0.0.1:5432\n"
        "bash: pytest: command not found\n"
    )

    confidences = [item.confidence for item in result.classifications]
    assert confidences == sorted(confidences, reverse=True)
    assert result.primary_category == FailureCategory.NETWORK
    assert len(result.classifications) <= 5


def test_metadata_conclusions_are_classified_without_logs() -> None:
    timed_out = classify_failure(
        [JobObservation(job_github_id=1, job_name="test", conclusion="timed_out", parsed_log=None)]
    )
    run_timed_out = classify_failure([], run_conclusion="timed_out")
    cancelled = classify_failure(
        [JobObservation(job_github_id=1, job_name="test", conclusion="cancelled", parsed_log=None)]
    )
    startup = classify_failure(
        [
            JobObservation(
                job_github_id=1,
                job_name="build",
                conclusion="startup_failure",
                parsed_log=None,
            )
        ]
    )

    assert timed_out.primary_category == FailureCategory.TIMEOUT
    assert run_timed_out.primary_category == FailureCategory.TIMEOUT
    assert cancelled.primary_category == FailureCategory.UNKNOWN
    assert cancelled.classifications[0].rule_id == "failure.unknown.cancelled.v1"
    assert startup.primary_category == FailureCategory.BUILD_CONFIGURATION
    assert startup.classifications[0].evidence[0].kind == "workflow_startup_failure"


def test_truncated_logs_add_a_limitation_to_the_summary() -> None:
    truncated = _classify("FAILED one\nFAILED two\n", max_lines=1)
    signals_truncated = _classify("FAILED one\nFAILED two\n", max_signals=1)

    assert truncated.limitations == (
        "At least one stored log was truncated; evidence may be incomplete.",
    )
    assert "truncated" in truncated.summary
    assert signals_truncated.limitations == (
        "Signal extraction reached its limit; evidence may be incomplete.",
    )
    assert "incomplete" in signals_truncated.summary


def test_explanations_do_not_echo_untrusted_excerpts() -> None:
    result = _classify("FAILED tests/test_api.py::test_super_secret_name\n")

    explanation = result.classifications[0].explanation
    assert "test_super_secret_name" not in explanation
    assert "FAILED" not in explanation
    assert "line(s) 1" in explanation
    assert result.classifications[0].evidence[0].excerpt.startswith("FAILED")


def test_confidence_is_always_bounded() -> None:
    result = _classify("".join("FAILED tests/test_x.py::test_y\n" for _ in range(50)))

    assert 0 <= result.overall_confidence <= 0.95
    for item in result.classifications:
        assert 0 <= item.confidence <= 0.95
