"""Investigation report API schemas.

Only persisted, deterministic report data is exposed. Raw log content and
storage locations are never part of these responses.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import ComparisonType, FailureCategory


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
