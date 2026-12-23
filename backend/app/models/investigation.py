"""Investigation pipeline state, reports, evidence and hypotheses.

An investigation is one attempt to explain one workflow run attempt. The
pipeline status lives in `investigation_jobs` (retryable, queue-friendly);
the immutable result lives in `investigation_reports` and its child tables.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import (
    ComparisonType,
    EvidenceSource,
    EvidenceType,
    FailureCategory,
    HypothesisRelationship,
    InvestigationStatus,
    enum_type,
)
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.workflow import WorkflowRun


def _confidence_check(column: str, name: str) -> CheckConstraint:
    return CheckConstraint(f"{column} IS NULL OR ({column} >= 0 AND {column} <= 1)", name=name)


class InvestigationJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Queue-facing state machine. One job per workflow run attempt.

    `workflow_run_id` is UNIQUE so a duplicate webhook delivery or a retried
    task cannot create a second investigation for the same run.
    """

    __tablename__ = "investigation_jobs"
    __table_args__ = (Index("ix_investigation_jobs_status_created", "status", "created_at"),)

    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    status: Mapped[InvestigationStatus] = mapped_column(
        enum_type(InvestigationStatus, "investigation_status"),
        nullable=False,
        default=InvestigationStatus.PENDING,
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    failure_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    task_id: Mapped[str | None] = mapped_column(String(255))
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)

    workflow_run: Mapped[WorkflowRun] = relationship(back_populates="investigation_job")
    report: Mapped[InvestigationReport | None] = relationship(
        back_populates="job", uselist=False, passive_deletes=True
    )


class InvestigationReport(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "investigation_reports"
    __table_args__ = (_confidence_check("overall_confidence", "overall_confidence_range"),)

    investigation_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_jobs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    summary: Mapped[str | None] = mapped_column(Text)
    primary_category: Mapped[FailureCategory] = mapped_column(
        enum_type(FailureCategory, "failure_category"),
        nullable=False,
        default=FailureCategory.UNKNOWN,
    )
    overall_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    engine_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1")
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    job: Mapped[InvestigationJob] = relationship(back_populates="report")
    workflow_run: Mapped[WorkflowRun] = relationship(back_populates="report")
    classifications: Mapped[list[FailureClassification]] = relationship(
        back_populates="report", cascade="all, delete-orphan", passive_deletes=True
    )
    evidence: Mapped[list[EvidenceItem]] = relationship(
        back_populates="report", cascade="all, delete-orphan", passive_deletes=True
    )
    hypotheses: Mapped[list[RootCauseHypothesis]] = relationship(
        back_populates="report", cascade="all, delete-orphan", passive_deletes=True
    )
    comparisons: Mapped[list[HistoricalComparison]] = relationship(
        back_populates="report", cascade="all, delete-orphan", passive_deletes=True
    )


class FailureClassification(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "failure_classifications"
    __table_args__ = (
        Index("ix_failure_classifications_report", "investigation_report_id"),
        _confidence_check("confidence", "failure_classifications_confidence_range"),
    )

    investigation_report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_reports.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[FailureCategory] = mapped_column(
        enum_type(FailureCategory, "classification_category"), nullable=False
    )
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(128), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    is_primary: Mapped[bool] = mapped_column(nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    report: Mapped[InvestigationReport] = relationship(back_populates="classifications")


class EvidenceItem(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "evidence_items"
    __table_args__ = (
        Index("ix_evidence_items_report", "investigation_report_id"),
        _confidence_check("relevance", "evidence_items_relevance_range"),
    )

    investigation_report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_reports.id", ondelete="CASCADE"), nullable=False
    )
    source_type: Mapped[EvidenceSource] = mapped_column(
        enum_type(EvidenceSource, "evidence_source"), nullable=False
    )
    evidence_type: Mapped[EvidenceType] = mapped_column(
        enum_type(EvidenceType, "evidence_type"), nullable=False
    )
    workflow_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_jobs.id", ondelete="SET NULL")
    )
    workflow_step_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_steps.id", ondelete="SET NULL")
    )
    workflow_log_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_logs.id", ondelete="SET NULL")
    )
    line_start: Mapped[int | None] = mapped_column(Integer)
    line_end: Mapped[int | None] = mapped_column(Integer)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    relevance: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    report: Mapped[InvestigationReport] = relationship(back_populates="evidence")
    hypothesis_links: Mapped[list[HypothesisEvidence]] = relationship(
        back_populates="evidence", cascade="all, delete-orphan", passive_deletes=True
    )


class RootCauseHypothesis(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "root_cause_hypotheses"
    __table_args__ = (
        UniqueConstraint("investigation_report_id", "rank", name="uq_hypotheses_report_rank"),
        _confidence_check("confidence", "hypotheses_confidence_range"),
    )

    investigation_report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_reports.id", ondelete="CASCADE"), nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[FailureCategory] = mapped_column(
        enum_type(FailureCategory, "hypothesis_category"), nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    uncertainty_note: Mapped[str | None] = mapped_column(Text)
    recommended_next_step: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    report: Mapped[InvestigationReport] = relationship(back_populates="hypotheses")
    evidence_links: Mapped[list[HypothesisEvidence]] = relationship(
        back_populates="hypothesis", cascade="all, delete-orphan", passive_deletes=True
    )


class HypothesisEvidence(Base):
    """Join table with a relationship attribute: evidence can support *or*
    contradict a hypothesis, and both directions are first-class data."""

    __tablename__ = "hypothesis_evidence"
    __table_args__ = (PrimaryKeyConstraint("hypothesis_id", "evidence_id", "relationship"),)

    hypothesis_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("root_cause_hypotheses.id", ondelete="CASCADE"), nullable=False
    )
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("evidence_items.id", ondelete="CASCADE"), nullable=False
    )
    link_type: Mapped[HypothesisRelationship] = mapped_column(
        "relationship",
        enum_type(HypothesisRelationship, "hypothesis_relationship"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    hypothesis: Mapped[RootCauseHypothesis] = relationship(back_populates="evidence_links")
    evidence: Mapped[EvidenceItem] = relationship(back_populates="hypothesis_links")


class HistoricalComparison(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "historical_comparisons"
    __table_args__ = (
        UniqueConstraint(
            "investigation_report_id",
            "baseline_workflow_run_id",
            name="uq_comparisons_report_baseline",
        ),
    )

    investigation_report_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    baseline_workflow_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="SET NULL")
    )
    comparison_type: Mapped[ComparisonType] = mapped_column(
        enum_type(ComparisonType, "comparison_type"), nullable=False
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict | None] = mapped_column(JSONB)
    limitations: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    report: Mapped[InvestigationReport] = relationship(back_populates="comparisons")
    baseline_run: Mapped[WorkflowRun | None] = relationship(foreign_keys=[baseline_workflow_run_id])
