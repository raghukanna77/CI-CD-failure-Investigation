"""GitHub installation and repository metadata queries."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.github import GithubInstallation, Repository


def get_installation_by_github_id(
    session: Session, installation_id: int
) -> GithubInstallation | None:
    return session.scalar(
        select(GithubInstallation).where(GithubInstallation.installation_id == installation_id)
    )


def get_installation_for_org(
    session: Session, organization_id: uuid.UUID, installation_id: int
) -> GithubInstallation | None:
    return session.scalar(
        select(GithubInstallation).where(
            GithubInstallation.organization_id == organization_id,
            GithubInstallation.installation_id == installation_id,
        )
    )


def list_installations_for_org(
    session: Session, organization_id: uuid.UUID
) -> Sequence[GithubInstallation]:
    statement = (
        select(GithubInstallation)
        .where(GithubInstallation.organization_id == organization_id)
        .options(selectinload(GithubInstallation.repositories))
        .order_by(GithubInstallation.created_at)
    )
    return session.scalars(statement).all()


def list_repositories_by_github_id(
    session: Session, installation_pk: uuid.UUID
) -> dict[int, Repository]:
    rows = session.scalars(
        select(Repository).where(Repository.installation_id == installation_pk)
    ).all()
    return {row.github_repository_id: row for row in rows}
