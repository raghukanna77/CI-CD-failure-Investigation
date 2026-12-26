"""Organisation, membership and organisation-scoped repository endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy import select

from app.api.deps import (
    CurrentUser,
    DbSession,
    OrganizationAccess,
    SettingsDep,
    require_organization_role,
)
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.models.enums import OrganizationRole
from app.models.github import GithubInstallation, Repository
from app.repositories.audit import list_audit_logs
from app.repositories.organizations import (
    count_owners,
    get_membership,
    list_members,
    list_organizations_with_roles,
)
from app.schemas.audit import AuditLogOut
from app.schemas.organizations import (
    MemberOut,
    MemberRoleUpdate,
    OrganizationDetail,
    OrganizationSummary,
)
from app.schemas.repositories import RepositoryOut
from app.security.permissions import can_assign_role, can_manage_member
from app.services.audit import record_audit, request_audit_metadata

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
    request: Request,
    settings: SettingsDep,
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
        previous_role = target.role
        target.role = payload.role
        ip_address, user_agent = request_audit_metadata(request, settings)
        record_audit(
            db,
            action="organization.member_role_updated",
            organization_id=access.organization.id,
            actor_user_id=access.membership.user_id,
            resource_type="organization_member",
            resource_id=target.id,
            ip_address=ip_address,
            user_agent=user_agent,
            context={
                "target_user_id": str(target.user_id),
                "previous_role": previous_role.value,
                "new_role": payload.role.value,
            },
        )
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
    request: Request,
    settings: SettingsDep,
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

    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="organization.member_removed",
        organization_id=access.organization.id,
        actor_user_id=access.membership.user_id,
        resource_type="organization_member",
        resource_id=target.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={"target_user_id": str(target.user_id), "role": target.role.value},
    )
    db.delete(target)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{organization_id}/audit-logs",
    response_model=list[AuditLogOut],
    summary="List audit events for an organization",
    description=(
        "Tenant-scoped append-only audit events (auth lifecycle, membership, "
        "GitHub integration, workflow/log access and investigation transitions), "
        "ordered newest first. Requires the admin role."
    ),
)
def list_organization_audit_logs(
    access: AdminAccess,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AuditLogOut]:
    rows = list_audit_logs(db, access.organization.id, limit=limit)
    return [
        AuditLogOut(
            id=row.id,
            action=row.action,
            resource_type=row.resource_type,
            resource_id=row.resource_id,
            actor_user_id=row.actor_user_id,
            actor_login=row.actor.login if row.actor is not None else None,
            ip_address=row.ip_address,
            user_agent=row.user_agent,
            context=row.context,
            created_at=row.created_at,
        )
        for row in rows
    ]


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
