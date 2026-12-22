"""Session and OAuth-state persistence helpers."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, joinedload

from app.models.session import OAuthState, UserSession


def add_session(
    session: Session,
    *,
    user_id: uuid.UUID,
    token_hash: str,
    expires_at: datetime,
    ip_address: str | None,
    user_agent: str | None,
    github_access_token_encrypted: str | None = None,
) -> UserSession:
    row = UserSession(
        user_id=user_id,
        token_hash=token_hash,
        expires_at=expires_at,
        ip_address=ip_address,
        user_agent=user_agent,
        github_access_token_encrypted=github_access_token_encrypted,
    )
    session.add(row)
    session.flush()
    return row


def get_active_session_by_hash(
    session: Session, token_hash: str, *, now: datetime
) -> UserSession | None:
    statement = (
        select(UserSession)
        .where(
            UserSession.token_hash == token_hash,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
        .options(joinedload(UserSession.user))
    )
    return session.scalar(statement)


def revoke_session(session: Session, row: UserSession, *, now: datetime) -> None:
    if row.revoked_at is None:
        row.revoked_at = now
        # Drop the stored GitHub user token on revocation (data minimisation).
        row.github_access_token_encrypted = None
        session.flush()


def revoke_all_sessions_for_user(session: Session, user_id: uuid.UUID, *, now: datetime) -> int:
    result = cast(
        CursorResult[Any],
        session.execute(
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        ),
    )
    return int(result.rowcount or 0)


def add_oauth_state(
    session: Session,
    *,
    state_hash: str,
    expires_at: datetime,
    redirect_uri: str | None,
    user_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
) -> OAuthState:
    row = OAuthState(
        state_hash=state_hash,
        expires_at=expires_at,
        redirect_uri=redirect_uri,
        user_id=user_id,
        organization_id=organization_id,
    )
    session.add(row)
    session.flush()
    return row


def consume_oauth_state(session: Session, state_hash: str, *, now: datetime) -> OAuthState | None:
    """Atomically mark a state as used; returns the row or None.

    ``UPDATE ... RETURNING`` makes consumption single-use even under concurrent
    callbacks: only one statement can flip ``consumed_at`` from NULL.
    """
    statement = (
        update(OAuthState)
        .where(
            OAuthState.state_hash == state_hash,
            OAuthState.consumed_at.is_(None),
            OAuthState.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(OAuthState)
    )
    return session.scalars(statement, execution_options={"populate_existing": True}).one_or_none()
