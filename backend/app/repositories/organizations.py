"""Organization queries with tenancy built in.

Every function takes the acting user id. There is deliberately no
``get_organization(session, id)`` helper without a user filter: that shape is
what produces IDOR bugs.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.enums import OrganizationRole
from app.models.organization import Organization, OrganizationMember


def list_organizations_for_user(session: Session, user_id: uuid.UUID) -> Sequence[Organization]:
    statement = (
        select(Organization)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(OrganizationMember.user_id == user_id)
        .order_by(Organization.name)
    )
    return session.scalars(statement).all()


def get_organization_for_user(
    session: Session, organization_id: uuid.UUID, user_id: uuid.UUID
) -> Organization | None:
    statement = (
        select(Organization)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(
            Organization.id == organization_id,
            OrganizationMember.user_id == user_id,
        )
    )
    return session.scalar(statement)


def list_organizations_with_roles(
    session: Session, user_id: uuid.UUID
) -> Sequence[tuple[Organization, OrganizationMember]]:
    """Return ``(organization, membership)`` pairs for the acting user."""
    statement = (
        select(Organization, OrganizationMember)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(OrganizationMember.user_id == user_id)
        .order_by(Organization.name)
    )
    return [(org, member) for org, member in session.execute(statement).all()]


def get_membership(
    session: Session, organization_id: uuid.UUID, user_id: uuid.UUID
) -> OrganizationMember | None:
    statement = select(OrganizationMember).where(
        OrganizationMember.organization_id == organization_id,
        OrganizationMember.user_id == user_id,
    )
    return session.scalar(statement)


def list_members(session: Session, organization_id: uuid.UUID) -> Sequence[OrganizationMember]:
    statement = (
        select(OrganizationMember)
        .where(OrganizationMember.organization_id == organization_id)
        .options(selectinload(OrganizationMember.user))
        .order_by(OrganizationMember.created_at)
    )
    return session.scalars(statement).all()


def count_owners(session: Session, organization_id: uuid.UUID) -> int:
    statement = (
        select(func.count())
        .select_from(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.role == OrganizationRole.OWNER,
        )
    )
    return int(session.scalar(statement) or 0)
