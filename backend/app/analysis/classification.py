"""Deterministic failure classification over parsed log signals.

The classifier is pure: it takes already-redacted, already-parsed observations
and returns ranked categories with confidence, rule ids and explanations. It
never calls an LLM, never executes log content, and never invents a cause when
the evidence is absent or only generic.

Scoring is intentionally simple and explainable:

* each category has a base confidence and a stable rule id;
* additional distinct signal kinds and additional occurrences add small,
  capped increments (never above 0.95);
* ties are broken by a fixed category priority, then category name;
* generic signals (``##[error]``, non-zero exit code, bare error lines) alone
  produce ``unknown`` rather than a guessed category.

Explanations contain only deterministic counts, kinds and line numbers - never
untrusted log excerpts. Excerpts are kept in ``ClassificationEvidence`` for the
evidence phase and are already bounded by the parser.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from app.models.enums import FailureCategory
from app.parsing.logs import LogSignal, ParsedLog

CLASSIFICATION_ENGINE_VERSION = "1"
MAX_CLASSIFICATIONS = 5

_INTEGRATION_MARKERS = (
    "integration",
    "e2e",
    "end-to-end",
    "cypress",
    "playwright",
    "selenium",
)
_COMPILE_MARKERS = (
    "error ts",
    "error[e",
    "compilation failed",
    "compile error",
    "compile failed",
    "cannot find symbol",
    "syntax error",
    "type mismatch",
    "not assignable",
    "rustc",
    "javac",
    "tsc ",
    "gcc",
    "clang",
)
_DEPENDENCY_MARKERS = (
    "eresolve",
    "npm err! code e",
    "could not resolve dependencies",
    "unable to resolve dependency",
    "no matching distribution",
    "could not find a version",
    "lockfile",
    "package-lock",
)
_BUILD_CONFIG_MARKERS = (
    "failed to solve",
    "dockerfile",
    "docker build",
    "invalid workflow",
    "unknown flag",
    "make: ***",
    "build failed",
    "npm err!",
)
_ENV_MARKERS = (
    "environment variable",
    "not set",
    "missing required",
    "permission denied",
    "no such file or directory",
    "command not found",
    "not recognized as an internal or external command",
    "exec format error",
    "cannot execute",
)
_GENERIC_KINDS = frozenset({"error_marker", "error_line", "exit_code"})

# category -> (rule_id, base_confidence)
_CATEGORY_RULES: dict[FailureCategory, tuple[str, float]] = {
    FailureCategory.RESOURCE_EXHAUSTION: ("failure.resource_exhaustion.memory.v1", 0.80),
    FailureCategory.TIMEOUT: ("failure.timeout.exceeded.v1", 0.75),
    FailureCategory.DEPENDENCY_INSTALLATION: ("failure.dependency_installation.resolve.v1", 0.75),
    FailureCategory.AUTHENTICATION: ("failure.authentication.denied.v1", 0.75),
    FailureCategory.NETWORK: ("failure.network.connectivity.v1", 0.72),
    FailureCategory.COMPILATION: ("failure.compilation.diagnostic.v1", 0.70),
    FailureCategory.LINTING: ("failure.linting.tool.v1", 0.70),
    FailureCategory.INTEGRATION_TEST: ("failure.integration_test.assertion.v1", 0.68),
    FailureCategory.UNIT_TEST: ("failure.unit_test.assertion.v1", 0.65),
    FailureCategory.BUILD_CONFIGURATION: ("failure.build_configuration.tooling.v1", 0.60),
    FailureCategory.ENVIRONMENT_CONFIGURATION: (
        "failure.environment_configuration.command.v1",
        0.60,
    ),
}

_PRIORITY: tuple[FailureCategory, ...] = (
    FailureCategory.RESOURCE_EXHAUSTION,
    FailureCategory.TIMEOUT,
    FailureCategory.AUTHENTICATION,
    FailureCategory.NETWORK,
    FailureCategory.DEPENDENCY_INSTALLATION,
    FailureCategory.COMPILATION,
    FailureCategory.LINTING,
    FailureCategory.INTEGRATION_TEST,
    FailureCategory.UNIT_TEST,
    FailureCategory.BUILD_CONFIGURATION,
    FailureCategory.ENVIRONMENT_CONFIGURATION,
    FailureCategory.UNKNOWN,
)
_PRIORITY_INDEX = {category: index for index, category in enumerate(_PRIORITY)}


@dataclass(frozen=True)
class JobObservation:
    """One job's parsed log and conclusion (or metadata-only when no log)."""

    job_github_id: int | None
    job_name: str | None
    conclusion: str | None
    parsed_log: ParsedLog | None


@dataclass(frozen=True)
class ClassificationEvidence:
    kind: str
    job_github_id: int | None
    job_name: str | None
    line_number: int | None
    section: str | None
    excerpt: str | None


@dataclass(frozen=True)
class Classification:
    category: FailureCategory
    confidence: float
    rule_id: str
    explanation: str
    evidence: tuple[ClassificationEvidence, ...]


@dataclass(frozen=True)
class ClassificationResult:
    primary_category: FailureCategory
    overall_confidence: float
    summary: str
    classifications: tuple[Classification, ...]
    logs_considered: int
    jobs_without_logs: int
    limitations: tuple[str, ...]


@dataclass
class _Match:
    category: FailureCategory
    evidence: list[ClassificationEvidence] = field(default_factory=list)


@dataclass(frozen=True)
class _Observation:
    kind: str
    category: FailureCategory | None
    evidence: ClassificationEvidence


def _text(signal: LogSignal, job_name: str | None) -> str:
    parts = [signal.excerpt, signal.section, job_name]
    return " ".join(part for part in parts if part).lower()


def _evidence_for(
    kind: str, signal: LogSignal | None, job: JobObservation
) -> ClassificationEvidence:
    if signal is None:
        return ClassificationEvidence(
            kind=kind,
            job_github_id=job.job_github_id,
            job_name=job.job_name,
            line_number=None,
            section=None,
            excerpt=None,
        )
    return ClassificationEvidence(
        kind=kind,
        job_github_id=job.job_github_id,
        job_name=job.job_name,
        line_number=signal.line_number,
        section=signal.section,
        excerpt=signal.excerpt,
    )


def _signal_observations(job: JobObservation) -> list[_Observation]:
    parsed = job.parsed_log
    if parsed is None:
        return []

    by_line: dict[int, set[str]] = defaultdict(set)
    for signal in parsed.signals:
        by_line[signal.line_number].add(signal.kind)

    observations: list[_Observation] = []
    for signal in parsed.signals:
        kind = signal.kind
        line_kinds = by_line[signal.line_number]
        text = _text(signal, job.job_name)
        evidence = _evidence_for(kind, signal, job)

        category: FailureCategory | None = None
        if kind == "build_error":
            if "lint_error" in line_kinds or "dependency_error" in line_kinds:
                continue
            if any(marker in text for marker in _COMPILE_MARKERS):
                category = FailureCategory.COMPILATION
            elif any(marker in text for marker in _DEPENDENCY_MARKERS):
                category = FailureCategory.DEPENDENCY_INSTALLATION
            elif any(marker in text for marker in _BUILD_CONFIG_MARKERS):
                category = FailureCategory.BUILD_CONFIGURATION
            else:
                category = FailureCategory.BUILD_CONFIGURATION
        elif kind == "lint_error":
            category = FailureCategory.LINTING
        elif kind == "test_failure":
            if any(marker in text for marker in _INTEGRATION_MARKERS):
                category = FailureCategory.INTEGRATION_TEST
            else:
                category = FailureCategory.UNIT_TEST
        elif kind == "dependency_error":
            category = FailureCategory.DEPENDENCY_INSTALLATION
        elif kind == "timeout":
            category = FailureCategory.TIMEOUT
        elif kind == "out_of_memory":
            category = FailureCategory.RESOURCE_EXHAUSTION
        elif kind == "network_error":
            category = FailureCategory.NETWORK
        elif kind == "auth_error":
            category = FailureCategory.AUTHENTICATION
        elif kind == "command_error":
            category = FailureCategory.ENVIRONMENT_CONFIGURATION
        elif kind == "exit_code" and signal.exit_code == 137:
            category = FailureCategory.RESOURCE_EXHAUSTION
        elif kind == "error_line":
            if any(marker in text for marker in _ENV_MARKERS):
                category = FailureCategory.ENVIRONMENT_CONFIGURATION
            elif any(marker in text for marker in _BUILD_CONFIG_MARKERS):
                category = FailureCategory.BUILD_CONFIGURATION
        observations.append(_Observation(kind=kind, category=category, evidence=evidence))
    return observations


def _metadata_observations(
    job: JobObservation, *, kind: str, category: FailureCategory | None
) -> list[_Observation]:
    return [
        _Observation(
            kind=kind,
            category=category,
            evidence=_evidence_for(kind, None, job),
        )
    ]


def _confidence(match: _Match) -> float:
    _rule_id, base = _CATEGORY_RULES[match.category]
    distinct_kinds = {evidence.kind for evidence in match.evidence}
    kind_bonus = 0.05 * min(max(len(distinct_kinds) - 1, 0), 3)
    occurrence_bonus = 0.02 * min(max(len(match.evidence) - 1, 0), 5)
    return round(min(base + kind_bonus + occurrence_bonus, 0.95), 3)


def _explanation(match: _Match) -> str:
    kinds = sorted({evidence.kind for evidence in match.evidence})
    lines = sorted(
        {evidence.line_number for evidence in match.evidence if evidence.line_number is not None}
    )
    job_ids = {
        evidence.job_github_id for evidence in match.evidence if evidence.job_github_id is not None
    }
    parts = [f"Detected {len(match.evidence)} supporting signal(s) ({', '.join(kinds)})"]
    if job_ids:
        parts.append(f"across {len(job_ids)} job(s)")
    if lines:
        shown = ", ".join(str(line) for line in lines[:10])
        suffix = " ..." if len(lines) > 10 else ""
        parts.append(f"at line(s) {shown}{suffix}")
    return "; ".join(parts) + "."


def _generic_unknown(
    observations: list[_Observation],
    *,
    logs_considered: int,
    jobs_without_logs: int,
) -> Classification:
    kinds = {observation.kind for observation in observations}
    if "cancelled" in kinds or "metadata_cancelled" in kinds:
        rule_id = "failure.unknown.cancelled.v1"
        confidence = 0.25
        explanation = "The job or run was cancelled; no specific root-cause signal was found."
    elif kinds & {"python_exception", "stack_trace"}:
        rule_id = "failure.unknown.exception_only.v1"
        confidence = 0.30
        explanation = (
            "A stack trace or exception was observed, but no specific failure category "
            "could be determined from it."
        )
    elif kinds & _GENERIC_KINDS:
        rule_id = "failure.unknown.generic_only.v1"
        confidence = 0.20
        explanation = (
            "Only generic error markers or a non-zero exit code were observed; "
            "the cause is not identifiable from the log alone."
        )
    elif logs_considered == 0:
        rule_id = "failure.unknown.no_logs.v1"
        confidence = 0.05
        explanation = "No stored logs were available for the failed run."
    elif jobs_without_logs > 0:
        rule_id = "failure.unknown.insufficient_evidence.v1"
        confidence = 0.10
        explanation = "No specific failure signal was found in the available logs."
    else:
        rule_id = "failure.unknown.no_signals.v1"
        confidence = 0.10
        explanation = "No failure signal was found in the stored logs."
    evidence = tuple(
        observation.evidence for observation in observations[:10] if observation.category is None
    )
    return Classification(
        category=FailureCategory.UNKNOWN,
        confidence=confidence,
        rule_id=rule_id,
        explanation=explanation,
        evidence=evidence,
    )


def classify_failure(
    jobs: list[JobObservation] | tuple[JobObservation, ...],
    *,
    run_conclusion: str | None = None,
) -> ClassificationResult:
    """Classify a failed run from job logs and conclusions.

    Returns at least one classification (``unknown`` when evidence is absent or
    generic). The result is deterministic for identical input.
    """
    observations: list[_Observation] = []
    logs_considered = 0
    jobs_without_logs = 0
    limitations: list[str] = []
    truncated = False

    for job in jobs:
        if job.parsed_log is not None:
            logs_considered += 1
            if job.parsed_log.truncated:
                truncated = True
            if job.parsed_log.signals_truncated:
                limitations.append(
                    "Signal extraction reached its limit; evidence may be incomplete."
                )
        else:
            jobs_without_logs += 1
        observations.extend(_signal_observations(job))

        conclusion = (job.conclusion or "").lower()
        if conclusion == "timed_out":
            observations.extend(
                _metadata_observations(
                    job, kind="metadata_timeout", category=FailureCategory.TIMEOUT
                )
            )
        elif conclusion == "startup_failure":
            observations.extend(
                _metadata_observations(
                    job,
                    kind="workflow_startup_failure",
                    category=FailureCategory.BUILD_CONFIGURATION,
                )
            )
        elif conclusion == "cancelled":
            observations.extend(
                _metadata_observations(job, kind="metadata_cancelled", category=None)
            )

    if jobs_without_logs > 0:
        limitations.append(f"No stored log was available for {jobs_without_logs} job(s).")
    if truncated:
        limitations.append("At least one stored log was truncated; evidence may be incomplete.")

    run_state = (run_conclusion or "").lower()
    synthetic_job = JobObservation(
        job_github_id=None,
        job_name=None,
        conclusion=run_state or None,
        parsed_log=None,
    )
    if run_state == "timed_out" and not any(
        observation.kind == "metadata_timeout" for observation in observations
    ):
        observations.extend(
            _metadata_observations(
                synthetic_job, kind="metadata_timeout", category=FailureCategory.TIMEOUT
            )
        )
    elif run_state == "startup_failure" and not any(
        observation.kind == "workflow_startup_failure" for observation in observations
    ):
        observations.extend(
            _metadata_observations(
                synthetic_job,
                kind="workflow_startup_failure",
                category=FailureCategory.BUILD_CONFIGURATION,
            )
        )
    elif run_state == "cancelled" and not any(
        observation.kind == "metadata_cancelled" for observation in observations
    ):
        observations.extend(
            _metadata_observations(synthetic_job, kind="metadata_cancelled", category=None)
        )

    matches: dict[FailureCategory, _Match] = {}
    for observation in observations:
        if observation.category is None:
            continue
        match = matches.setdefault(observation.category, _Match(observation.category))
        match.evidence.append(observation.evidence)

    classifications: list[Classification] = []
    for category, match in matches.items():
        rule_id, _base = _CATEGORY_RULES[category]
        classifications.append(
            Classification(
                category=category,
                confidence=_confidence(match),
                rule_id=rule_id,
                explanation=_explanation(match),
                evidence=tuple(match.evidence),
            )
        )

    classifications.sort(
        key=lambda item: (
            -item.confidence,
            _PRIORITY_INDEX[item.category],
            item.category.value,
        )
    )
    classifications = classifications[:MAX_CLASSIFICATIONS]

    if not classifications:
        classifications = [
            _generic_unknown(
                observations,
                logs_considered=logs_considered,
                jobs_without_logs=jobs_without_logs,
            )
        ]

    primary = classifications[0]
    summary_parts = [
        f"Primary failure category: {primary.category.value} "
        f"(confidence {primary.confidence:.3f}, rule {primary.rule_id})."
    ]
    others = classifications[1:]
    if others:
        rendered = ", ".join(f"{item.category.value} ({item.confidence:.3f})" for item in others)
        summary_parts.append(f"Other possible categories: {rendered}.")
    summary_parts.extend(limitations)
    summary = " ".join(summary_parts)

    return ClassificationResult(
        primary_category=primary.category,
        overall_confidence=primary.confidence,
        summary=summary,
        classifications=tuple(classifications),
        logs_considered=logs_considered,
        jobs_without_logs=jobs_without_logs,
        limitations=tuple(limitations),
    )
