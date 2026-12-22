"""Repository API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    github_repository_id: int
    owner_login: str
    name: str
    full_name: str
    default_branch: str | None
    language: str | None
    private: bool
    archived: bool
    monitoring_enabled: bool
    created_at: datetime
    updated_at: datetime


class RepositoryUpdate(BaseModel):
    """Mutable fields only.

    ``installation_id``, ``github_repository_id`` and ownership fields are not
    part of this schema and ``extra="forbid"`` rejects any attempt to send them.
    """

    model_config = ConfigDict(extra="forbid")

    monitoring_enabled: bool
