"""GitHub App API schemas.

No token or private-key field exists in any response model: installation
access tokens stay inside the server-side client cache.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import AccountType
from app.schemas.repositories import RepositoryOut


class InstallationStartOut(BaseModel):
    install_url: str


class GithubInstallationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    installation_id: int
    account_login: str
    account_type: AccountType
    suspended_at: datetime | None
    created_at: datetime
    repositories: list[RepositoryOut]
