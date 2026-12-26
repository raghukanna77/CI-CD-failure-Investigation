"""Repository-scoped endpoints. Access is checked against the owning tenant."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import (
    DbSession,
    RepositoryAccess,
    SettingsDep,
    require_repository_role,
)
from app.models.enums import OrganizationRole
from app.schemas.repositories import RepositoryOut, RepositoryUpdate
from app.services.audit import record_audit, request_audit_metadata

router = APIRouter(prefix="/repositories", tags=["repositories"])

ViewerRepository = Annotated[
    RepositoryAccess, Depends(require_repository_role(OrganizationRole.VIEWER))
]
DeveloperRepository = Annotated[
    RepositoryAccess, Depends(require_repository_role(OrganizationRole.DEVELOPER))
]


@router.get(
    "/{repository_id}",
    response_model=RepositoryOut,
    summary="Get a repository",
)
def get_repository(access: ViewerRepository) -> RepositoryOut:
    return RepositoryOut.model_validate(access.repository)


@router.patch(
    "/{repository_id}",
    response_model=RepositoryOut,
    summary="Update repository monitoring settings",
)
def update_repository(
    payload: RepositoryUpdate,
    request: Request,
    settings: SettingsDep,
    access: DeveloperRepository,
    db: DbSession,
) -> RepositoryOut:
    repository = access.repository
    repository.monitoring_enabled = payload.monitoring_enabled
    ip_address, user_agent = request_audit_metadata(request, settings)
    record_audit(
        db,
        action="repository.monitoring_updated",
        organization_id=repository.installation.organization_id,
        actor_user_id=access.membership.user_id,
        resource_type="repository",
        resource_id=repository.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={"monitoring_enabled": bool(repository.monitoring_enabled)},
    )
    db.commit()
    db.refresh(repository)
    return RepositoryOut.model_validate(repository)
