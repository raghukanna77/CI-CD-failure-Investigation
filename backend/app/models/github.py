"""GitHub App installations and the repositories they expose."""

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
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import AccountType, enum_type
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.organization import Organization
    from app.models.workflow import WorkflowRun


class GithubInstallation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A GitHub App installation. One organization can have several."""

    __tablename__ = "github_installations"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    installation_id: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    account_login: Mapped[str] = mapped_column(String(255), nullable=False)
    account_type: Mapped[AccountType] = mapped_column(
        enum_type(AccountType, "github_account_type"), nullable=False
    )
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    organization: Mapped[Organization] = relationship(back_populates="installations")
    repositories: Mapped[list[Repository]] = relationship(
        back_populates="installation", cascade="all, delete-orphan", passive_deletes=True
    )


class Repository(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "repositories"
    __table_args__ = (
        UniqueConstraint(
            "installation_id",
            "github_repository_id",
            name="uq_repositories_installation_github_id",
        ),
        Index("ix_repositories_full_name", "full_name"),
    )

    installation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("github_installations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    github_repository_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    owner_login: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(511), nullable=False)
    default_branch: Mapped[str | None] = mapped_column(String(255))
    language: Mapped[str | None] = mapped_column(String(100))
    private: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    monitoring_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    installation: Mapped[GithubInstallation] = relationship(back_populates="repositories")
    workflow_runs: Mapped[list[WorkflowRun]] = relationship(
        back_populates="repository", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<Repository {self.full_name}>"
