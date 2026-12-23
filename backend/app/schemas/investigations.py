"""Investigation report API schemas.

Only persisted, deterministic report data is exposed. Raw log content, storage
locations and storage keys are never part of these responses. Evidence messages
are bounded, redacted excerpts or deterministic metadata descriptions.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    ComparisonType,
    EvidenceSource,
    EvidenceType,
    FailureCategory,
    HypothesisRelationship,
    InvestigationStatus,
)


class FailureClassificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    category: FailureCategory
    confidence: float = Field(ge=0, le=1)
    rule_id: str
    explanation: str
    is_primary: bool


class HistoricalComparisonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    baseline_workflow_run_id: uuid.UUID | None
    comparison_type: ComparisonType
    summary: str
    details: dict | None
    limitations: str | None
    created_at: datetime


class EvidenceItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_type: EvidenceSource
    evidence_type: EvidenceType
    workflow_job_id: uuid.UUID | None
    workflow_step_id: uuid.UUID | None
    line_start: int | None
    line_end: int | None
    message: str
    relevance: float = Field(ge=0, le=1)
    created_at: datetime


class HypothesisEvidenceOut(BaseModel):
    evidence_id: uuid.UUID
    relationship: HypothesisRelationship


class RootCauseHypothesisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    rank: int
    category: FailureCategory
    description: str
    confidence: float = Field(ge=0, le=1)
    uncertainty_note: str | None
    recommended_next_step: str | None
    created_at: datetime
    evidence: list[HypothesisEvidenceOut]


class InvestigationReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    investigation_job_id: uuid.UUID
    workflow_run_id: uuid.UUID
    summary: str | None
    primary_category: FailureCategory
    overall_confidence: float | None = Field(default=None, ge=0, le=1)
    engine_version: str
    generated_at: datetime
    classifications: list[FailureClassificationOut]
    comparisons: list[HistoricalComparisonOut]
    evidence: list[EvidenceItemOut]
    hypotheses: list[RootCauseHypothesisOut]


class InvestigationJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_run_id: uuid.UUID
    status: InvestigationStatus
    attempt: int
    max_attempts: int
    failure_count: int
    queued_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    error_code: str | None
    error_message: str | None
