"""Organisation and membership API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import OrganizationRole


class OrganizationSummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    role: OrganizationRole


class OrganizationDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    github_account_id: int | None
    created_at: datetime


class MemberOut(BaseModel):
    user_id: uuid.UUID
    login: str
    name: str | None
    role: OrganizationRole


class MemberRoleUpdate(BaseModel):
    """Only the role is mutable. Extra keys are rejected (mass-assignment guard)."""

    model_config = ConfigDict(extra="forbid")

    role: OrganizationRole
