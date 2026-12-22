"""User lookups."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User


def get_user_by_id(session: Session, user_id: uuid.UUID) -> User | None:
    return session.get(User, user_id)


def get_user_by_github_id(session: Session, github_user_id: int) -> User | None:
    return session.scalar(select(User).where(User.github_user_id == github_user_id))
