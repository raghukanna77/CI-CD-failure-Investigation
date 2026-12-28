"""Authentication and authorization dependencies for API routes.

Every protected route depends on one of these; authorization is never left to
the frontend. Cross-tenant lookups deliberately return ``404`` so the API does
not reveal whether another tenant's object exists.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_db
from app.core.exceptions import (
    ForbiddenError,
    GitHubAppNotConfiguredError,
    NotFoundError,
    OAuthNotConfiguredError,
    UnauthenticatedError,
)
from app.integrations.github_app import GitHubAppClient
from app.integrations.github_oauth import GitHubOAuthClient
from app.models.github import Repository
from app.models.organization import Organization, OrganizationMember
from app.models.session import UserSession
from app.models.user import User
from app.orchestration.dispatcher import TaskDispatcher
from app.repositories.github_repositories import get_repository_for_user
from app.repositories.organizations import get_membership
from app.security.permissions import role_at_least
from app.services.auth import authenticate_session
from app.storage.logs import LogStorage, build_log_storage

DbSession = Annotated[Session, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def get_log_storage(settings: SettingsDep) -> LogStorage:
    return build_log_storage(settings)


LogStorageDep = Annotated[LogStorage, Depends(get_log_storage)]


def get_github_oauth_client(settings: SettingsDep) -> GitHubOAuthClient:
    client_id = settings.github_oauth_client_id
    client_secret = settings.github_oauth_client_secret
    if not client_id or client_secret is None:
        raise OAuthNotConfiguredError()
    return GitHubOAuthClient(
        client_id=client_id,
        client_secret=client_secret.get_secret_value(),
        redirect_uri=settings.github_oauth_redirect_uri,
    )


@lru_cache(maxsize=8)
def _cached_github_app_client(
    app_id: int,
    private_key_pem: str,
    base_url: str,
    max_retries: int,
    timeout_seconds: float,
    refresh_margin_seconds: int,
) -> GitHubAppClient:
    return GitHubAppClient(
        app_id=app_id,
        private_key_pem=private_key_pem,
        base_url=base_url,
        max_retries=max_retries,
        timeout_seconds=timeout_seconds,
        refresh_margin_seconds=refresh_margin_seconds,
    )


def get_github_app_client(settings: SettingsDep) -> GitHubAppClient:
    """Return a process-wide client so installation tokens stay cached.

    The cache key includes the private key PEM (kept in process memory only,
    never logged). A settings change or restart produces a fresh client.
    """
    app_id = settings.github_app_id
    if app_id is None:
        # Do not read the mounted PEM path at all when GitHub App is disabled.
        raise GitHubAppNotConfiguredError()
    private_key = settings.github_private_key_pem
    if private_key is None:
        raise GitHubAppNotConfiguredError()
    return _cached_github_app_client(
        app_id,
        private_key,
        settings.github_api_base_url,
        settings.github_max_retries,
        settings.github_timeout_seconds,
        settings.github_token_refresh_margin_seconds,
    )


def get_current_session(request: Request, db: DbSession, settings: SettingsDep) -> UserSession:
    raw_token = request.cookies.get(settings.session_cookie_name)
    session_row = authenticate_session(db, raw_token)
    if session_row is None:
        raise UnauthenticatedError()
    return session_row


CurrentSession = Annotated[UserSession, Depends(get_current_session)]


def get_current_user(session_row: CurrentSession) -> User:
    return session_row.user


CurrentUser = Annotated[User, Depends(get_current_user)]


@dataclass(frozen=True)
class OrganizationAccess:
    organization: Organization
    membership: OrganizationMember

    @property
    def role(self):
        return self.membership.role


def require_organization_role(minimum):
    """Build a dependency that resolves the organisation via membership."""

    def dependency(
        organization_id: uuid.UUID,
        db: DbSession,
        user: CurrentUser,
    ) -> OrganizationAccess:
        membership = get_membership(db, organization_id, user.id)
        if membership is None:
            raise NotFoundError("Organization not found.")
        if not role_at_least(membership.role, minimum):
            raise ForbiddenError("Your role does not permit this action.")
        organization = db.get(Organization, organization_id)
        if organization is None:
            raise NotFoundError("Organization not found.")
        return OrganizationAccess(organization=organization, membership=membership)

    return dependency


@dataclass(frozen=True)
class RepositoryAccess:
    repository: Repository
    membership: OrganizationMember


def require_repository_role(minimum):
    """Resolve a repository scoped to the user and check the tenant role."""

    def dependency(
        repository_id: uuid.UUID,
        db: DbSession,
        user: CurrentUser,
    ) -> RepositoryAccess:
        repository = get_repository_for_user(db, repository_id, user.id)
        if repository is None:
            raise NotFoundError("Repository not found.")
        organization_id = repository.installation.organization_id
        membership = get_membership(db, organization_id, user.id)
        if membership is None:
            # Should be unreachable because the scoped query joins membership.
            raise NotFoundError("Repository not found.")
        if not role_at_least(membership.role, minimum):
            raise ForbiddenError("Your role does not permit this action.")
        return RepositoryAccess(repository=repository, membership=membership)

    return dependency


def get_task_dispatcher(request: Request) -> TaskDispatcher | None:
    """Return the app-level task dispatcher (None in inline mode)."""
    return request.app.state.task_dispatcher


TaskDispatcherDep = Annotated[TaskDispatcher | None, Depends(get_task_dispatcher)]
