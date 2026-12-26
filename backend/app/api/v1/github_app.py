"""GitHub App installation endpoints.

Linking an installation requires the Admin role on the target organisation,
and the callback additionally proves via GitHub that the signed-in user can
see that installation (see ``app/services/github_app.py``).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from app.api.deps import (
    CurrentSession,
    DbSession,
    OrganizationAccess,
    SettingsDep,
    get_github_app_client,
    require_organization_role,
)
from app.integrations.github_app import GitHubAppClient
from app.models.enums import OrganizationRole
from app.repositories.github_installations import list_installations_for_org
from app.schemas.github import GithubInstallationOut, InstallationStartOut
from app.services import github_app as github_app_service
from app.services.audit import request_audit_metadata

router = APIRouter(tags=["github-app"])

STATE_COOKIE_PATH = "/api/v1/github"

ViewerAccess = Annotated[
    OrganizationAccess, Depends(require_organization_role(OrganizationRole.VIEWER))
]
AdminAccess = Annotated[
    OrganizationAccess, Depends(require_organization_role(OrganizationRole.ADMIN))
]
OwnerAccess = Annotated[
    OrganizationAccess, Depends(require_organization_role(OrganizationRole.OWNER))
]
AppClient = Annotated[GitHubAppClient, Depends(get_github_app_client)]


@router.post(
    "/organizations/{organization_id}/github/installations/start",
    response_model=InstallationStartOut,
    summary="Start the GitHub App installation flow",
)
def start_installation(
    request: Request,
    access: AdminAccess,
    session_row: CurrentSession,
    settings: SettingsDep,
    db: DbSession,
    response: Response,
) -> InstallationStartOut:
    ip_address, user_agent = request_audit_metadata(request, settings)
    install_url, state = github_app_service.start_installation_flow(
        db,
        settings=settings,
        user=session_row.user,
        organization_id=access.organization.id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    response.set_cookie(
        key=settings.github_install_state_cookie_name,
        value=state,
        max_age=settings.github_install_state_ttl_seconds,
        httponly=True,
        secure=settings.session_cookie_secure_resolved,
        samesite="lax",
        path=STATE_COOKIE_PATH,
    )
    return InstallationStartOut(install_url=install_url)


@router.get(
    "/organizations/{organization_id}/github/installations",
    response_model=list[GithubInstallationOut],
    summary="List GitHub App installations for an organization",
)
def list_installations(access: ViewerAccess, db: DbSession) -> list[GithubInstallationOut]:
    installations = list_installations_for_org(db, access.organization.id)
    return [GithubInstallationOut.model_validate(row) for row in installations]


@router.post(
    "/organizations/{organization_id}/github/installations/{installation_id}/sync",
    response_model=GithubInstallationOut,
    summary="Refresh installation repositories from GitHub",
)
def sync_installation(
    installation_id: int,
    request: Request,
    access: AdminAccess,
    session_row: CurrentSession,
    settings: SettingsDep,
    db: DbSession,
    client: AppClient,
) -> GithubInstallationOut:
    ip_address, user_agent = request_audit_metadata(request, settings)
    installation = github_app_service.resync_installation(
        db,
        settings=settings,
        client=client,
        user=session_row.user,
        session_row=session_row,
        organization_id=access.organization.id,
        installation_id=installation_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return GithubInstallationOut.model_validate(installation)


@router.delete(
    "/organizations/{organization_id}/github/installations/{installation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Unlink a GitHub App installation",
)
def unlink_installation(
    installation_id: int,
    request: Request,
    access: OwnerAccess,
    session_row: CurrentSession,
    settings: SettingsDep,
    db: DbSession,
) -> Response:
    ip_address, user_agent = request_audit_metadata(request, settings)
    github_app_service.unlink_installation(
        db,
        organization_id=access.organization.id,
        installation_id=installation_id,
        actor_user_id=session_row.user_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


callback_router = APIRouter(prefix="/github", tags=["github-app"])


@callback_router.get(
    "/install/callback",
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
    summary="Complete the GitHub App installation flow",
    description=(
        "Validates the single-use state bound to the user and organisation, "
        "verifies via GitHub that the signed-in user can access the installation, "
        "links it, syncs selected repositories and redirects to the frontend "
        "GitHub integration page."
    ),
)
def installation_callback(
    request: Request,
    session_row: CurrentSession,
    settings: SettingsDep,
    db: DbSession,
    client: AppClient,
    installation_id: int | None = Query(default=None),
    setup_action: str | None = Query(default=None),
    state: str | None = Query(default=None),
) -> RedirectResponse:
    state_cookie = request.cookies.get(settings.github_install_state_cookie_name)
    ip_address, user_agent = request_audit_metadata(request, settings)
    installation = github_app_service.complete_installation_setup(
        db,
        settings=settings,
        client=client,
        user=session_row.user,
        session_row=session_row,
        state=state,
        state_cookie=state_cookie,
        installation_id=installation_id,
        setup_action=setup_action,
        ip_address=ip_address,
        user_agent=user_agent,
    )

    redirect_url = (
        f"{settings.frontend_url.rstrip('/')}/organizations/{installation.organization_id}/github"
    )
    response = RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)
    response.delete_cookie(
        key=settings.github_install_state_cookie_name,
        path=STATE_COOKIE_PATH,
        httponly=True,
        secure=settings.session_cookie_secure_resolved,
        samesite="lax",
    )
    return response
