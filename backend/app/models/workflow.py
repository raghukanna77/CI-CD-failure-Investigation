"""Workflow runs, jobs, steps and stored log references."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.github import Repository
    from app.models.investigation import InvestigationJob, InvestigationReport


class WorkflowRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A GitHub Actions workflow run attempt.

    GitHub can re-run a run; each attempt gets its own row because its jobs,
    logs and conclusions differ. `status`/`conclusion` stay plain strings
    because GitHub adds values over time and an unknown value must not break
    ingestion.
    """

    __tablename__ = "workflow_runs"
    __table_args__ = (
        UniqueConstraint(
            "repository_id",
            "github_run_id",
            "run_attempt",
            name="uq_workflow_runs_repository_run_attempt",
        ),
        Index("ix_workflow_runs_repository_created", "repository_id", "created_at"),
        Index("ix_workflow_runs_repository_conclusion", "repository_id", "conclusion"),
    )

    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    github_run_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    workflow_id: Mapped[int | None] = mapped_column(BigInteger)
    workflow_name: Mapped[str | None] = mapped_column(String(255))
    head_branch: Mapped[str | None] = mapped_column(String(255))
    head_sha: Mapped[str | None] = mapped_column(String(64))
    event: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str | None] = mapped_column(String(32))
    conclusion: Mapped[str | None] = mapped_column(String(32))
    run_attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    run_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    html_url: Mapped[str | None] = mapped_column(Text)
    actor_login: Mapped[str | None] = mapped_column(String(255))

    repository: Mapped[Repository] = relationship(back_populates="workflow_runs")
    jobs: Mapped[list[WorkflowJob]] = relationship(
        back_populates="workflow_run", cascade="all, delete-orphan", passive_deletes=True
    )
    investigation_job: Mapped[InvestigationJob | None] = relationship(
        back_populates="workflow_run", uselist=False, passive_deletes=True
    )
    report: Mapped[InvestigationReport | None] = relationship(
        back_populates="workflow_run", uselist=False, passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<WorkflowRun {self.github_run_id} attempt={self.run_attempt}>"


class WorkflowJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "workflow_jobs"
    __table_args__ = (
        UniqueConstraint("workflow_run_id", "github_job_id", name="uq_workflow_jobs_run_github_id"),
    )

    workflow_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    github_job_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str | None] = mapped_column(String(32))
    conclusion: Mapped[str | None] = mapped_column(String(32))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    runner_name: Mapped[str | None] = mapped_column(String(255))
    runner_group_name: Mapped[str | None] = mapped_column(String(255))
    labels: Mapped[list[str] | None] = mapped_column(JSONB)

    workflow_run: Mapped[WorkflowRun] = relationship(back_populates="jobs")
    steps: Mapped[list[WorkflowStep]] = relationship(
        back_populates="job", cascade="all, delete-orphan", passive_deletes=True
    )
    log: Mapped[WorkflowLog | None] = relationship(
        back_populates="job", uselist=False, passive_deletes=True
    )


class WorkflowStep(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "workflow_steps"
    __table_args__ = (
        UniqueConstraint("workflow_job_id", "number", name="uq_workflow_steps_job_number"),
    )

    workflow_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str | None] = mapped_column(String(32))
    conclusion: Mapped[str | None] = mapped_column(String(32))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped[WorkflowJob] = relationship(back_populates="steps")


class WorkflowLog(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Metadata for a stored log artifact.

    The log body lives in object storage; only the reference and integrity
    metadata are kept in PostgreSQL. `storage_key` must never contain
    credentials or be exposed verbatim to clients.
    """

    __tablename__ = "workflow_logs"

    workflow_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_jobs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))
    redaction_version: Mapped[str | None] = mapped_column(String(32))
    content_type: Mapped[str] = mapped_column(String(64), nullable=False, default="text/plain")
    is_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped[WorkflowJob] = relationship(back_populates="log")
