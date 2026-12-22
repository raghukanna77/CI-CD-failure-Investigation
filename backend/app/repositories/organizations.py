"""Organization queries with tenancy built in.

Every function takes the acting user id. There is deliberately no
``get_organization(session, id)`` helper without a user filter: that shape is
what produces IDOR bugs.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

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
