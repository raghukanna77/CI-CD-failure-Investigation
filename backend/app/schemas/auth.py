"""Auth API schemas."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict

from app.models.enums import OrganizationRole


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    login: str
    name: str | None
    email: str | None
    avatar_url: str | None


class MembershipOut(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    organization_slug: str
    role: OrganizationRole


class MeResponse(BaseModel):
    user: UserOut
    memberships: list[MembershipOut]
