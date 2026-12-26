"""GitHub App installation synchronisation.

Ownership rule: an installation can only be linked to an organisation after
the GitHub API confirms that the acting user's OAuth token can see that
installation (``GET /user/installations``). Installation IDs are sequential
integers, so trusting the callback parameter alone would let any signed-in
user claim someone else's installation.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    GitHubAppNotConfiguredError,
    NotFoundError,
    UpstreamServiceError,
)
from app.integrations.github_app import GitHubAppClient, RepositoryInfo
from app.models.enums import AccountType
from app.models.github import GithubInstallation, Repository
from app.models.session import UserSession
from app.models.user import User
from app.repositories import sessions as session_repo
from app.repositories.github_installations import (
    get_installation_by_github_id,
    get_installation_for_org,
    list_repositories_by_github_id,
)
from app.security.crypto import decrypt_secret
from app.security.tokens import generate_token, hash_token, tokens_match
from app.services.audit import record_audit

logger = logging.getLogger(__name__)

INSTALL_URL_TEMPLATE = "https://github.com/apps/{slug}/installations/new"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def build_install_url(settings: Settings, state: str) -> str:
    if not settings.github_app_configured or not settings.github_app_slug:
        raise GitHubAppNotConfiguredError()
    return (
        f"{INSTALL_URL_TEMPLATE.format(slug=settings.github_app_slug)}"
        f"?{urlencode({'state': state})}"
    )


def start_installation_flow(
    db: Session,
    *,
    settings: Settings,
    user: User,
    organization_id: uuid.UUID,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[str, str]:
    """Create a single-use, user+org-bound state row and return the install URL."""
    state = generate_token()
    session_repo.add_oauth_state(
        db,
        state_hash=hash_token(state),
        expires_at=_utcnow() + timedelta(seconds=settings.github_install_state_ttl_seconds),
        redirect_uri=settings.github_oauth_redirect_uri,
        user_id=user.id,
        organization_id=organization_id,
    )
    record_audit(
        db,
        action="github.installation_flow_started",
        organization_id=organization_id,
        actor_user_id=user.id,
        resource_type="organization",
        resource_id=organization_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return build_install_url(settings, state), state


def _user_github_token(session_row: UserSession, settings: Settings) -> str:
    token = decrypt_secret(
        session_row.github_access_token_encrypted, secret_key=settings.secret_key_value
    )
    if not token:
        raise BadRequestError("GitHub authorization is missing; sign in with GitHub again.")
    return token


def verify_user_can_access_installation(
    client: GitHubAppClient, *, user_token: str, installation_id: int
) -> None:
    accessible = client.list_user_installations(user_token)
    if installation_id not in accessible:
        raise ForbiddenError("You do not have access to this GitHub installation.")


def complete_installation_setup(
    db: Session,
    *,
    settings: Settings,
    client: GitHubAppClient,
    user: User,
    session_row: UserSession,
    state: str | None,
    state_cookie: str | None,
    installation_id: int | None,
    setup_action: str | None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> GithubInstallation:
    if not state or not state_cookie or not tokens_match(state, state_cookie):
        raise BadRequestError("Invalid installation state.")
    if installation_id is None:
        raise BadRequestError("Missing installation_id.")
    if setup_action not in (None, "install", "update"):
        raise BadRequestError("Unsupported GitHub setup action.")

    now = _utcnow()
    state_row = session_repo.consume_oauth_state(db, hash_token(state), now=now)
    if state_row is None:
        db.rollback()
        raise BadRequestError("Installation state is expired or already used.")
    if state_row.user_id != user.id or state_row.organization_id is None:
        db.rollback()
        raise BadRequestError("Installation state does not match the signed-in user.")

    user_token = _user_github_token(session_row, settings)
    verify_user_can_access_installation(
        client, user_token=user_token, installation_id=installation_id
    )
    return sync_installation(
        db,
        client=client,
        organization_id=state_row.organization_id,
        installation_id=installation_id,
        actor_user_id=user.id,
        ip_address=ip_address,
        user_agent=user_agent,
        audit_action="github.installation_linked",
    )


def sync_installation(
    db: Session,
    *,
    client: GitHubAppClient,
    organization_id: uuid.UUID,
    installation_id: int,
    actor_user_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    audit_action: str | None = None,
) -> GithubInstallation:
    """Create or refresh an installation and its repositories from GitHub."""
    existing = get_installation_by_github_id(db, installation_id)
    if existing is not None and existing.organization_id != organization_id:
        raise ConflictError("This GitHub installation is already linked to another organization.")

    info = client.get_installation(installation_id)
    account_type = (
        AccountType.USER if info.account_type.lower() == "user" else AccountType.ORGANIZATION
    )
    repository_count = 0

    if existing is None:
        installation = GithubInstallation(
            organization_id=organization_id,
            installation_id=installation_id,
            account_login=info.account_login,
            account_type=account_type,
            suspended_at=info.suspended_at,
        )
        db.add(installation)
        db.flush()
    else:
        installation = existing
        installation.account_login = info.account_login
        installation.account_type = account_type
        installation.suspended_at = info.suspended_at
        db.flush()

    if info.suspended_at is None:
        try:
            repositories = client.list_installation_repositories(installation_id)
        except NotFoundError as exc:
            installation.suspended_at = _utcnow()
            db.commit()
            raise ConflictError("This GitHub installation is no longer available.") from exc
        except UpstreamServiceError:
            db.rollback()
            raise
        repository_count = len(repositories)
        _upsert_repositories(db, installation, repositories)

    if audit_action:
        record_audit(
            db,
            action=audit_action,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            resource_type="github_installation",
            resource_id=installation_id,
            ip_address=ip_address,
            user_agent=user_agent,
            context={
                "repositories": repository_count,
                "suspended": info.suspended_at is not None,
            },
        )
    db.commit()
    db.refresh(installation)
    logger.info(
        "Synchronised GitHub installation %s for organization %s",
        installation_id,
        organization_id,
    )
    return installation


def _upsert_repositories(
    db: Session, installation: GithubInstallation, incoming: list[RepositoryInfo]
) -> None:
    existing = list_repositories_by_github_id(db, installation.id)
    incoming_ids = {repo.github_repository_id for repo in incoming}
    # Repositories deselected from the installation are removed locally; the
    # schema cascades their workflow runs so no orphaned data remains.
    for github_id, stale_row in existing.items():
        if github_id not in incoming_ids:
            db.delete(stale_row)
    for repo in incoming:
        row = existing.get(repo.github_repository_id)
        if row is None:
            db.add(
                Repository(
                    installation_id=installation.id,
                    github_repository_id=repo.github_repository_id,
                    owner_login=repo.owner_login,
                    name=repo.name,
                    full_name=repo.full_name,
                    default_branch=repo.default_branch,
                    language=repo.language,
                    private=repo.private,
                    archived=repo.archived,
                    monitoring_enabled=False,
                )
            )
        else:
            row.owner_login = repo.owner_login
            row.name = repo.name
            row.full_name = repo.full_name
            row.default_branch = repo.default_branch
            row.language = repo.language
            row.private = repo.private
            row.archived = repo.archived
    db.flush()


def resync_installation(
    db: Session,
    *,
    settings: Settings,
    client: GitHubAppClient,
    user: User,
    session_row: UserSession,
    organization_id: uuid.UUID,
    installation_id: int,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> GithubInstallation:
    existing = get_installation_for_org(db, organization_id, installation_id)
    if existing is None:
        raise NotFoundError("GitHub installation not found.")
    user_token = _user_github_token(session_row, settings)
    verify_user_can_access_installation(
        client, user_token=user_token, installation_id=installation_id
    )
    return sync_installation(
        db,
        client=client,
        organization_id=organization_id,
        installation_id=installation_id,
        actor_user_id=user.id,
        ip_address=ip_address,
        user_agent=user_agent,
        audit_action="github.installation_synced",
    )


def unlink_installation(
    db: Session,
    *,
    organization_id: uuid.UUID,
    installation_id: int,
    actor_user_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    installation = get_installation_for_org(db, organization_id, installation_id)
    if installation is None:
        raise NotFoundError("GitHub installation not found.")
    record_audit(
        db,
        action="github.installation_unlinked",
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        resource_type="github_installation",
        resource_id=installation_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.delete(installation)
    db.commit()
