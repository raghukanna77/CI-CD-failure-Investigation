"""Organisation, membership and organisation-scoped repository endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, OrganizationAccess, require_organization_role
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.models.enums import OrganizationRole
from app.models.github import GithubInstallation, Repository
from app.repositories.organizations import (
    count_owners,
    get_membership,
    list_members,
    list_organizations_with_roles,
)
from app.schemas.organizations import (
    MemberOut,
    MemberRoleUpdate,
    OrganizationDetail,
    OrganizationSummary,
)
from app.schemas.repositories import RepositoryOut
from app.security.permissions import can_assign_role, can_manage_member

router = APIRouter(prefix="/organizations", tags=["organizations"])

ViewerAccess = Annotated[
    OrganizationAccess, Depends(require_organization_role(OrganizationRole.VIEWER))
]
AdminAccess = Annotated[
    OrganizationAccess, Depends(require_organization_role(OrganizationRole.ADMIN))
]


@router.get("", response_model=list[OrganizationSummary], summary="List my organizations")
def list_my_organizations(user: CurrentUser, db: DbSession) -> list[OrganizationSummary]:
    return [
        OrganizationSummary(
            id=organization.id,
            name=organization.name,
            slug=organization.slug,
            role=membership.role,
        )
        for organization, membership in list_organizations_with_roles(db, user.id)
    ]


@router.get(
    "/{organization_id}",
    response_model=OrganizationDetail,
    summary="Get an organization",
)
def get_organization(access: ViewerAccess) -> OrganizationDetail:
    return OrganizationDetail.model_validate(access.organization)


@router.get(
    "/{organization_id}/members",
    response_model=list[MemberOut],
    summary="List organization members",
)
def get_members(access: ViewerAccess, db: DbSession) -> list[MemberOut]:
    return [
        MemberOut(
            user_id=member.user_id,
            login=member.user.login,
            name=member.user.name,
            role=member.role,
        )
        for member in list_members(db, access.organization.id)
    ]


@router.patch(
    "/{organization_id}/members/{user_id}",
    response_model=MemberOut,
    summary="Change a member's role",
)
def update_member_role(
    user_id: uuid.UUID,
    payload: MemberRoleUpdate,
    access: AdminAccess,
    db: DbSession,
) -> MemberOut:
    target = get_membership(db, access.organization.id, user_id)
    if target is None:
        raise NotFoundError("Member not found.")

    actor_role = access.membership.role
    if not can_manage_member(actor_role, target.role):
        raise ForbiddenError("Your role cannot manage this member.")
    if not can_assign_role(actor_role, payload.role):
        raise ForbiddenError("Your role cannot grant that role.")

    if (
        target.role is OrganizationRole.OWNER
        and payload.role is not OrganizationRole.OWNER
        and count_owners(db, access.organization.id) <= 1
    ):
        raise ConflictError("An organization must keep at least one owner.")

    if target.role is not payload.role:
        target.role = payload.role
        db.commit()
        db.refresh(target)

    return MemberOut(
        user_id=target.user_id,
        login=target.user.login,
        name=target.user.name,
        role=target.role,
    )


@router.delete(
    "/{organization_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a member",
)
def remove_member(
    user_id: uuid.UUID,
    access: AdminAccess,
    db: DbSession,
) -> Response:
    target = get_membership(db, access.organization.id, user_id)
    if target is None:
        raise NotFoundError("Member not found.")

    if not can_manage_member(access.membership.role, target.role):
        raise ForbiddenError("Your role cannot manage this member.")
    if target.role is OrganizationRole.OWNER and count_owners(db, access.organization.id) <= 1:
        raise ConflictError("An organization must keep at least one owner.")

    db.delete(target)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{organization_id}/repositories",
    response_model=list[RepositoryOut],
    summary="List repositories connected to an organization",
)
def list_organization_repositories(access: ViewerAccess, db: DbSession) -> list[RepositoryOut]:
    statement = (
        select(Repository)
        .join(GithubInstallation, Repository.installation_id == GithubInstallation.id)
        .where(GithubInstallation.organization_id == access.organization.id)
        .order_by(Repository.full_name)
    )
    repositories = db.scalars(statement).all()
    return [RepositoryOut.model_validate(repository) for repository in repositories]
