"""Repository queries scoped to the acting user's organizations.

The join path is ``repositories -> github_installations -> organization_members``.
It is the only supported way to fetch a repository for an API caller; a lookup
by id alone would allow cross-tenant access.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.github import GithubInstallation, Repository
from app.models.organization import OrganizationMember


def _user_scope(user_id: uuid.UUID):
    return (
        select(Repository)
        .join(GithubInstallation, Repository.installation_id == GithubInstallation.id)
        .join(
            OrganizationMember,
            OrganizationMember.organization_id == GithubInstallation.organization_id,
        )
        .where(OrganizationMember.user_id == user_id)
        .options(selectinload(Repository.installation))
    )


def list_repositories_for_user(session: Session, user_id: uuid.UUID) -> Sequence[Repository]:
    statement = _user_scope(user_id).order_by(Repository.full_name)
    return session.scalars(statement).all()


def get_repository_for_user(
    session: Session, repository_id: uuid.UUID, user_id: uuid.UUID
) -> Repository | None:
    statement = _user_scope(user_id).where(Repository.id == repository_id)
    return session.scalar(statement)
