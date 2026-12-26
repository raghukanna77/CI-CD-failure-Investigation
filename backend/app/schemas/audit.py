"""Audit log response schema."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class AuditLogOut(BaseModel):
    id: uuid.UUID
    action: str
    resource_type: str | None
    resource_id: str | None
    actor_user_id: uuid.UUID | None
    actor_login: str | None
    ip_address: str | None
    user_agent: str | None
    context: dict[str, Any] | None
    created_at: datetime
