"""Authentication service: OAuth login, session issuance and revocation.

Transaction boundaries live here: each public function commits on success and
rolls back on unexpected failure, so route handlers stay thin.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import BadRequestError
from app.integrations.github_oauth import GitHubOAuthClient, GitHubUserProfile
from app.models.enums import OrganizationRole
from app.models.organization import Organization, OrganizationMember
from app.models.session import UserSession
from app.models.user import User
from app.repositories import sessions as session_repo
from app.repositories.users import get_user_by_github_id
from app.security.crypto import encrypt_secret
from app.security.tokens import generate_token, hash_token, tokens_match
from app.services.audit import record_audit

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def start_oauth_login(
    db: Session, *, settings: Settings, client: GitHubOAuthClient
) -> tuple[str, str]:
    """Create a single-use state row and return ``(authorize_url, state)``."""
    now = _utcnow()
    state = generate_token()
    session_repo.add_oauth_state(
        db,
        state_hash=hash_token(state),
        expires_at=now + timedelta(seconds=settings.oauth_state_ttl_seconds),
        redirect_uri=settings.github_oauth_redirect_uri,
    )
    db.commit()
    return client.build_authorize_url(state), state


def complete_oauth_login(
    db: Session,
    *,
    settings: Settings,
    client: GitHubOAuthClient,
    code: str | None,
    state: str | None,
    state_cookie: str | None,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User, str]:
    """Validate state, exchange the code, upsert the user and open a session.

    Returns the user and the *raw* session token. The token is only ever
    written to an HttpOnly cookie; the database stores its hash.
    """
    if not code or not state:
        raise BadRequestError("Missing OAuth code or state.")
    if not state_cookie or not tokens_match(state, state_cookie):
        raise BadRequestError("Invalid OAuth state.")

    now = _utcnow()
    if session_repo.consume_oauth_state(db, hash_token(state), now=now) is None:
        db.rollback()
        raise BadRequestError("OAuth state is expired or already used.")

    access_token = client.exchange_code(code)
    profile = client.fetch_profile(access_token)

    user = _upsert_user(db, profile, now)
    _ensure_personal_organization(db, user, profile)
    raw_token = _issue_session(
        db,
        user_id=user.id,
        settings=settings,
        now=now,
        ip_address=ip_address,
        user_agent=user_agent,
        github_access_token=access_token,
    )
    record_audit(
        db,
        action="auth.login",
        actor_user_id=user.id,
        resource_type="user",
        resource_id=user.id,
        ip_address=ip_address,
        user_agent=user_agent,
        context={"provider": "github"},
    )
    db.commit()
    logger.info("User signed in (user_id=%s)", user.id)
    return user, raw_token


def _upsert_user(db: Session, profile: GitHubUserProfile, now: datetime) -> User:
    user = get_user_by_github_id(db, profile.id)
    if user is None:
        user = User(
            github_user_id=profile.id,
            login=profile.login,
            name=profile.name,
            email=profile.email,
            avatar_url=profile.avatar_url,
            last_login_at=now,
        )
        db.add(user)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise BadRequestError("This GitHub account conflicts with an existing user.") from None
        return user

    user.login = profile.login
    user.name = profile.name
    user.email = profile.email
    user.avatar_url = profile.avatar_url
    user.last_login_at = now
    db.flush()
    return user


def _ensure_personal_organization(db: Session, user: User, profile: GitHubUserProfile) -> None:
    """Give every user a personal organisation on first login.

    Later, GitHub App installations attach to organisations; the personal
    organisation is the default tenant for a solo developer.
    """
    existing = db.scalar(
        select(OrganizationMember.id).where(OrganizationMember.user_id == user.id).limit(1)
    )
    if existing is not None:
        return

    base_slug = (profile.login.lower() or "user")[:80]
    slug = base_slug
    suffix = 0
    while db.scalar(select(Organization.id).where(Organization.slug == slug)) is not None:
        suffix += 1
        slug = f"{base_slug}-{suffix}"

    organization = Organization(
        name=profile.login or "Personal",
        slug=slug,
        github_account_id=profile.id,
        created_by_user_id=user.id,
    )
    db.add(organization)
    db.flush()
    db.add(
        OrganizationMember(
            organization_id=organization.id,
            user_id=user.id,
            role=OrganizationRole.OWNER,
        )
    )
    db.flush()


def _issue_session(
    db: Session,
    *,
    user_id: uuid.UUID,
    settings: Settings,
    now: datetime,
    ip_address: str | None,
    user_agent: str | None,
    github_access_token: str | None = None,
) -> str:
    raw_token = generate_token()
    encrypted_token = (
        encrypt_secret(github_access_token, secret_key=settings.secret_key_value)
        if github_access_token
        else None
    )
    session_repo.add_session(
        db,
        user_id=user_id,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(seconds=settings.session_ttl_seconds),
        ip_address=ip_address,
        user_agent=user_agent,
        github_access_token_encrypted=encrypted_token,
    )
    return raw_token


def authenticate_session(
    db: Session, raw_token: str | None, *, now: datetime | None = None
) -> UserSession | None:
    if not raw_token:
        return None
    return session_repo.get_active_session_by_hash(db, hash_token(raw_token), now=now or _utcnow())


def logout(
    db: Session,
    raw_token: str | None,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    if not raw_token:
        return
    now = _utcnow()
    row = session_repo.get_active_session_by_hash(db, hash_token(raw_token), now=now)
    if row is not None:
        record_audit(
            db,
            action="auth.logout",
            actor_user_id=row.user_id,
            resource_type="user",
            resource_id=row.user_id,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        session_repo.revoke_session(db, row, now=now)
        db.commit()
