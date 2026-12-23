"""Deterministic evidence assembly and root-cause hypothesis generation.

Pure logic: consumes the deterministic classification result, comparison plans
and workflow metadata, and produces bounded evidence drafts plus ranked
hypotheses with explicit evidence links. No LLM is used. Evidence messages are
already-redacted, bounded excerpts from stored logs or deterministic metadata
descriptions; hypothesis descriptions/recommendations never echo log excerpts.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from app.analysis.classification import Classification, ClassificationResult
from app.analysis.comparison import COMPARISON_LABELS, ComparisonPlan
from app.models.enums import (
    EvidenceSource,
    EvidenceType,
    FailureCategory,
    HypothesisRelationship,
)

EVIDENCE_ENGINE_VERSION = "1"
MAX_EVIDENCE_ITEMS = 100
MAX_EVIDENCE_PER_CLASSIFICATION = 25
MAX_FAILED_STEP_EVIDENCE = 20
MAX_HYPOTHESES = 5
MAX_EVIDENCE_MESSAGE_CHARS = 500

_METADATA_KINDS = frozenset({"metadata_timeout", "metadata_cancelled", "workflow_startup_failure"})
_STACK_KINDS = frozenset({"python_exception", "stack_trace"})
_DURATION_CATEGORIES = frozenset({FailureCategory.TIMEOUT, FailureCategory.RESOURCE_EXHAUSTION})

_SOURCE_ORDER = {
    EvidenceSource.LOG: 0,
    EvidenceSource.METADATA: 1,
    EvidenceSource.COMPARISON: 2,
    EvidenceSource.WORKFLOW_DEFINITION: 3,
}

_HYPOTHESIS_TEMPLATES: dict[FailureCategory, str] = {
    FailureCategory.DEPENDENCY_INSTALLATION: (
        "The run likely failed because dependencies could not be installed or resolved."
    ),
    FailureCategory.COMPILATION: (
        "The run likely failed during compilation because of compiler diagnostics."
    ),
    FailureCategory.UNIT_TEST: "The run likely failed because one or more unit tests failed.",
    FailureCategory.INTEGRATION_TEST: (
        "The run likely failed because one or more integration or end-to-end tests failed."
    ),
    FailureCategory.LINTING: (
        "The run likely failed because linting or static analysis checks failed."
    ),
    FailureCategory.BUILD_CONFIGURATION: (
        "The run likely failed because of the build or workflow configuration."
    ),
    FailureCategory.ENVIRONMENT_CONFIGURATION: (
        "The run likely failed because the runner environment or command configuration "
        "was incorrect."
    ),
    FailureCategory.NETWORK: (
        "The run likely failed because a required network connection failed."
    ),
    FailureCategory.AUTHENTICATION: (
        "The run likely failed because an authentication or authorization step was rejected."
    ),
    FailureCategory.RESOURCE_EXHAUSTION: (
        "The run likely failed because the job exhausted memory or hit resource limits."
    ),
    FailureCategory.TIMEOUT: "The run likely failed because a job or step exceeded its time limit.",
    FailureCategory.UNKNOWN: (
        "No deterministic root cause could be established from the available evidence."
    ),
}

_NEXT_STEPS: dict[FailureCategory, str] = {
    FailureCategory.DEPENDENCY_INSTALLATION: (
        "Verify dependency manifests and lockfiles, then reproduce the install step locally."
    ),
    FailureCategory.COMPILATION: (
        "Inspect the first compiler diagnostic in the failing job log and fix the reported "
        "source or type error."
    ),
    FailureCategory.UNIT_TEST: "Run the failing unit tests locally and inspect their assertions.",
    FailureCategory.INTEGRATION_TEST: (
        "Run the failing integration or end-to-end tests locally and inspect service "
        "dependencies and fixtures."
    ),
    FailureCategory.LINTING: "Run the linter locally and fix the reported violations.",
    FailureCategory.BUILD_CONFIGURATION: (
        "Review the build and workflow configuration and reproduce the failing build step."
    ),
    FailureCategory.ENVIRONMENT_CONFIGURATION: (
        "Verify required environment variables, tools, and paths in the workflow configuration."
    ),
    FailureCategory.NETWORK: (
        "Check network access to the failing dependency or endpoint and retry the job."
    ),
    FailureCategory.AUTHENTICATION: (
        "Verify credentials, token permissions, and authentication configuration."
    ),
    FailureCategory.RESOURCE_EXHAUSTION: (
        "Reduce memory usage or raise runner resources, then re-run the job."
    ),
    FailureCategory.TIMEOUT: (
        "Inspect slow steps and increase the timeout or optimize the workload."
    ),
    FailureCategory.UNKNOWN: (
        "Collect complete job logs or additional metadata and re-run the investigation."
    ),
}


@dataclass(frozen=True)
class FailedStep:
    """Metadata about a failed step (no log text)."""

    job_github_id: int | None
    job_name: str | None
    step_number: int | None
    step_name: str | None
    conclusion: str | None


@dataclass(frozen=True)
class EvidenceDraft:
    key: str
    source_type: EvidenceSource
    evidence_type: EvidenceType
    job_github_id: int | None
    step_number: int | None
    line_number: int | None
    message: str
    relevance: float
    classification_category: FailureCategory | None


@dataclass(frozen=True)
class HypothesisDraft:
    rank: int
    category: FailureCategory
    description: str
    confidence: float
    uncertainty_note: str | None
    recommended_next_step: str | None
    evidence_links: tuple[tuple[str, HypothesisRelationship], ...]


@dataclass(frozen=True)
class InvestigationNarrative:
    evidence: tuple[EvidenceDraft, ...]
    hypotheses: tuple[HypothesisDraft, ...]


def _clean_text(value: str, *, limit: int = MAX_EVIDENCE_MESSAGE_CHARS) -> str:
    """Strip control characters and bound message length deterministically."""
    cleaned = "".join(
        character
        for character in value
        if character in "\n\t" or (ord(character) >= 32 and ord(character) != 127)
    )
    cleaned = cleaned.strip()
    if len(cleaned) > limit:
        return cleaned[: limit - 3] + "..."
    return cleaned


def _bounded(value: float) -> float:
    return round(min(max(value, 0.0), 0.95), 3)


def _evidence_key(
    *,
    source_type: EvidenceSource,
    evidence_type: EvidenceType,
    job_github_id: int | None,
    step_number: int | None,
    line_number: int | None,
    kind: str,
    message: str,
) -> str:
    raw = "|".join(
        "" if part is None else str(part)
        for part in (
            source_type.value,
            evidence_type.value,
            job_github_id,
            step_number,
            line_number,
            kind,
            message,
        )
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _job_label(job_name: str | None) -> str:
    cleaned = _clean_text(job_name or "", limit=120)
    return f"Job '{cleaned}'" if cleaned else "The workflow run"


def _metadata_message(kind: str, job_name: str | None) -> str:
    label = _job_label(job_name)
    if kind == "metadata_timeout":
        return f"{label} conclusion was timed_out."
    if kind == "workflow_startup_failure":
        return f"{label} conclusion was startup_failure."
    if kind == "metadata_cancelled":
        return f"{label} conclusion was cancelled."
    return f"{label} produced metadata signal '{kind}'."


def _classification_evidence(
    classification: Classification,
) -> list[EvidenceDraft]:
    drafts: list[EvidenceDraft] = []
    for item in classification.evidence[:MAX_EVIDENCE_PER_CLASSIFICATION]:
        if item.kind in _METADATA_KINDS:
            source_type = EvidenceSource.METADATA
            evidence_type = EvidenceType.OTHER
            message = _metadata_message(item.kind, item.job_name)
            line_number = None
        else:
            source_type = EvidenceSource.LOG
            evidence_type = (
                EvidenceType.STACK_TRACE
                if item.kind in _STACK_KINDS
                else EvidenceType.ERROR_MESSAGE
            )
            message = _clean_text(item.excerpt or "") or f"Observed signal: {item.kind}."
            line_number = item.line_number
        key = _evidence_key(
            source_type=source_type,
            evidence_type=evidence_type,
            job_github_id=item.job_github_id,
            step_number=None,
            line_number=line_number,
            kind=item.kind,
            message=message,
        )
        drafts.append(
            EvidenceDraft(
                key=key,
                source_type=source_type,
                evidence_type=evidence_type,
                job_github_id=item.job_github_id,
                step_number=None,
                line_number=line_number,
                message=message,
                relevance=_bounded(classification.confidence),
                classification_category=classification.category,
            )
        )
    return drafts


def _failed_step_evidence(steps: list[FailedStep]) -> list[EvidenceDraft]:
    drafts: list[EvidenceDraft] = []
    ordered = sorted(
        steps,
        key=lambda step: (
            step.job_github_id if step.job_github_id is not None else -1,
            step.step_number if step.step_number is not None else -1,
            step.step_name or "",
        ),
    )
    for step in ordered[:MAX_FAILED_STEP_EVIDENCE]:
        job_label = _job_label(step.job_name)
        step_name = _clean_text(step.step_name or "", limit=120)
        conclusion = _clean_text(step.conclusion or "failure", limit=32)
        step_label = f"step {step.step_number}" if step.step_number is not None else "a step"
        if step_name:
            step_label += f" '{step_name}'"
        message = f"{job_label} {step_label} concluded with '{conclusion}'."
        key = _evidence_key(
            source_type=EvidenceSource.METADATA,
            evidence_type=EvidenceType.FAILED_STEP,
            job_github_id=step.job_github_id,
            step_number=step.step_number,
            line_number=None,
            kind="failed_step",
            message=message,
        )
        drafts.append(
            EvidenceDraft(
                key=key,
                source_type=EvidenceSource.METADATA,
                evidence_type=EvidenceType.FAILED_STEP,
                job_github_id=step.job_github_id,
                step_number=step.step_number,
                line_number=None,
                message=message,
                relevance=0.5,
                classification_category=None,
            )
        )
    return drafts


def _comparison_evidence(comparisons: tuple[ComparisonPlan, ...]) -> list[EvidenceDraft]:
    drafts: list[EvidenceDraft] = []
    for plan in comparisons:
        details = plan.details
        if details.get("duration_anomaly") is not True:
            continue
        target = details.get("target") or {}
        baseline = details.get("baseline") or {}
        target_duration = target.get("duration_seconds")
        baseline_duration = baseline.get("duration_seconds")
        baseline_run_id = baseline.get("github_run_id")
        ratio = details.get("duration_ratio")
        label = COMPARISON_LABELS.get(plan.comparison_type, "earlier")
        ratio_text = f" ({ratio:.2f}x)" if isinstance(ratio, int | float) else ""
        message = (
            f"Run duration {target_duration}s was longer than the {label} baseline "
            f"run #{baseline_run_id} ({baseline_duration}s){ratio_text}."
        )
        message = _clean_text(message)
        key = _evidence_key(
            source_type=EvidenceSource.COMPARISON,
            evidence_type=EvidenceType.DURATION_ANOMALY,
            job_github_id=None,
            step_number=None,
            line_number=None,
            kind=f"duration_anomaly:{plan.comparison_type.value}",
            message=message,
        )
        drafts.append(
            EvidenceDraft(
                key=key,
                source_type=EvidenceSource.COMPARISON,
                evidence_type=EvidenceType.DURATION_ANOMALY,
                job_github_id=None,
                step_number=None,
                line_number=None,
                message=message,
                relevance=0.6,
                classification_category=None,
            )
        )
    return drafts


def _uncertainty_note(confidence: float, limitations: tuple[str, ...]) -> str | None:
    parts = [item.strip() for item in limitations if item.strip()]
    if confidence < 0.5:
        parts.append("Confidence is low; additional evidence is needed.")
    elif confidence < 0.75:
        parts.append("Confidence is moderate; additional evidence may refine this hypothesis.")
    if not parts:
        return None
    return " ".join(parts)


def _description(classification: Classification) -> str:
    template = _HYPOTHESIS_TEMPLATES[classification.category]
    return f"{template} {classification.explanation}"


def _dedupe_and_sort(drafts: list[EvidenceDraft]) -> list[EvidenceDraft]:
    by_key: dict[str, EvidenceDraft] = {}
    for draft in drafts:
        existing = by_key.get(draft.key)
        if existing is None or draft.relevance > existing.relevance:
            by_key[draft.key] = draft
    ordered = sorted(
        by_key.values(),
        key=lambda draft: (
            -draft.relevance,
            _SOURCE_ORDER[draft.source_type],
            draft.job_github_id if draft.job_github_id is not None else -1,
            draft.line_number if draft.line_number is not None else -1,
            draft.evidence_type.value,
            draft.message,
        ),
    )
    return ordered[:MAX_EVIDENCE_ITEMS]


def build_investigation_narrative(
    result: ClassificationResult,
    *,
    comparisons: tuple[ComparisonPlan, ...] = (),
    failed_steps: tuple[FailedStep, ...] | list[FailedStep] = (),
    limitations: tuple[str, ...] = (),
) -> InvestigationNarrative:
    """Build bounded evidence drafts and ranked hypotheses deterministically."""
    evidence_by_category: dict[FailureCategory, list[EvidenceDraft]] = {}
    all_drafts: list[EvidenceDraft] = []
    for classification in result.classifications:
        drafts = _classification_evidence(classification)
        evidence_by_category[classification.category] = drafts
        all_drafts.extend(drafts)

    failed_step_drafts = _failed_step_evidence(list(failed_steps))
    comparison_drafts = _comparison_evidence(tuple(comparisons))
    all_drafts.extend(failed_step_drafts)
    all_drafts.extend(comparison_drafts)

    evidence = _dedupe_and_sort(all_drafts)
    evidence_keys = {draft.key for draft in evidence}
    failed_step_keys_by_job: dict[int | None, list[str]] = {}
    for draft in failed_step_drafts:
        if draft.key in evidence_keys:
            failed_step_keys_by_job.setdefault(draft.job_github_id, []).append(draft.key)
    comparison_keys = [draft.key for draft in comparison_drafts if draft.key in evidence_keys]

    hypotheses: list[HypothesisDraft] = []
    all_limitations = tuple(dict.fromkeys((*result.limitations, *limitations)))
    for index, classification in enumerate(result.classifications[:MAX_HYPOTHESES]):
        category = classification.category
        confidence = _bounded(classification.confidence)
        link_keys: list[str] = []
        if category is FailureCategory.UNKNOWN:
            link_keys.extend(draft.key for draft in evidence)
        else:
            link_keys.extend(
                draft.key
                for draft in evidence_by_category.get(category, [])
                if draft.key in evidence_keys
            )
            job_ids = {
                item.job_github_id
                for item in classification.evidence
                if item.job_github_id is not None
            }
            for job_id in sorted(job_ids):
                link_keys.extend(failed_step_keys_by_job.get(job_id, []))
            if category in _DURATION_CATEGORIES:
                link_keys.extend(comparison_keys)
        seen: set[str] = set()
        links: list[tuple[str, HypothesisRelationship]] = []
        for key in link_keys:
            if key in seen:
                continue
            seen.add(key)
            links.append((key, HypothesisRelationship.SUPPORTS))
        hypotheses.append(
            HypothesisDraft(
                rank=index + 1,
                category=category,
                description=_description(classification),
                confidence=confidence,
                uncertainty_note=_uncertainty_note(confidence, all_limitations),
                recommended_next_step=_NEXT_STEPS[category],
                evidence_links=tuple(links),
            )
        )

    return InvestigationNarrative(evidence=tuple(evidence), hypotheses=tuple(hypotheses))
