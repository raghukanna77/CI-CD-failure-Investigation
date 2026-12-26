"""GitHub OAuth authentication endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import RedirectResponse

from app.api.deps import (
    CurrentSession,
    CurrentUser,
    DbSession,
    SettingsDep,
    get_github_oauth_client,
)
from app.core.exceptions import BadRequestError
from app.integrations.github_oauth import GitHubOAuthClient
from app.models.user import User
from app.repositories.organizations import list_organizations_with_roles
from app.schemas.auth import MembershipOut, MeResponse, UserOut
from app.security.csrf import derive_csrf_token
from app.services import auth as auth_service
from app.services.audit import request_audit_metadata

router = APIRouter(prefix="/auth", tags=["auth"])

OAuthClient = Annotated[GitHubOAuthClient, Depends(get_github_oauth_client)]


@router.get(
    "/github/login",
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
    summary="Start GitHub OAuth login",
    description=(
        "Creates a single-use OAuth state row, sets the short-lived HttpOnly "
        "`cifi_oauth_state` cookie and redirects the browser to GitHub."
    ),
)
def github_login(
    settings: SettingsDep,
    db: DbSession,
    client: OAuthClient,
) -> RedirectResponse:
    authorize_url, state = auth_service.start_oauth_login(db, settings=settings, client=client)
    response = RedirectResponse(url=authorize_url, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        key=settings.oauth_state_cookie_name,
        value=state,
        max_age=settings.oauth_state_ttl_seconds,
        httponly=True,
        secure=settings.session_cookie_secure_resolved,
        samesite="lax",
        path="/api/v1/auth",
    )
    return response


@router.get(
    "/github/callback",
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
    summary="Complete GitHub OAuth login",
    description=(
        "Validates the single-use state and authorization code, revokes any prior "
        "session presented by the browser, creates a server-side session, sets the "
        "HttpOnly session cookie and redirects to `FRONTEND_URL`."
    ),
)
def github_callback(
    request: Request,
    settings: SettingsDep,
    db: DbSession,
    client: OAuthClient,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    if error:
        raise BadRequestError("GitHub authorization was denied or failed.")

    state_cookie = request.cookies.get(settings.oauth_state_cookie_name)
    ip_address, user_agent = request_audit_metadata(request, settings)
    _user, raw_token = auth_service.complete_oauth_login(
        db,
        settings=settings,
        client=client,
        code=code,
        state=state,
        state_cookie=state_cookie,
        ip_address=ip_address,
        user_agent=user_agent,
    )

    # Revoke a previous session presented by the same browser (session fixation
    # defence) before issuing the new cookie.
    previous = request.cookies.get(settings.session_cookie_name)
    if previous:
        auth_service.logout(db, previous, ip_address=ip_address, user_agent=user_agent)

    response = RedirectResponse(url=settings.frontend_url, status_code=status.HTTP_302_FOUND)
    response.delete_cookie(
        key=settings.oauth_state_cookie_name,
        path="/api/v1/auth",
        httponly=True,
        secure=settings.session_cookie_secure_resolved,
        samesite="lax",
    )
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.session_cookie_secure_resolved,
        samesite="lax",
        path="/",
    )
    return response


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the current session",
    description=(
        "Revokes the current server-side session and clears the session cookie. "
        "Cookie-authenticated calls require the `X-CSRF-Token` header."
    ),
)
def logout(request: Request, settings: SettingsDep, db: DbSession) -> Response:
    raw_token = request.cookies.get(settings.session_cookie_name)
    ip_address, user_agent = request_audit_metadata(request, settings)
    auth_service.logout(db, raw_token, ip_address=ip_address, user_agent=user_agent)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        secure=settings.session_cookie_secure_resolved,
        samesite="lax",
    )
    return response


@router.get(
    "/csrf",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Issue the CSRF header for the current session",
    description=(
        "Returns the per-session CSRF token in the `X-CSRF-Token` response "
        "header. Browsers keep it in memory and send it on mutations."
    ),
)
def csrf_token(request: Request, settings: SettingsDep, session_row: CurrentSession) -> Response:
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise BadRequestError("A session cookie is required.")
    token = derive_csrf_token(raw_token, secret_key=settings.secret_key_value)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.headers["X-CSRF-Token"] = token
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/me", response_model=MeResponse, summary="Current user and memberships")
def me(user: CurrentUser, db: DbSession) -> MeResponse:
    memberships = [
        MembershipOut(
            organization_id=organization.id,
            organization_name=organization.name,
            organization_slug=organization.slug,
            role=membership.role,
        )
        for organization, membership in list_organizations_with_roles(db, user.id)
    ]
    return MeResponse(user=_user_out(user), memberships=memberships)


def _user_out(user: User) -> UserOut:
    return UserOut.model_validate(user)
