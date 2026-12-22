"""Subset schemas for GitHub webhook payloads.

Only fields the application actually consumes are declared. Unknown fields are
ignored so GitHub can add fields without breaking ingestion. Every model is
strict about the fields it needs: a signed but malformed payload is recorded as
a failed delivery instead of corrupting domain tables.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class _WebhookModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class OwnerData(_WebhookModel):
    login: str


class RepositoryData(_WebhookModel):
    id: int
    name: str
    full_name: str
    private: bool = True
    default_branch: str | None = None
    language: str | None = None
    archived: bool = False
    owner: OwnerData | None = None


class InstallationAccount(_WebhookModel):
    login: str
    type: str = "Organization"


class InstallationData(_WebhookModel):
    id: int
    account: InstallationAccount
    suspended_at: datetime | None = None


class InstallationRef(_WebhookModel):
    id: int


class RepositoryRef(_WebhookModel):
    id: int
    full_name: str


class InstallationEventPayload(_WebhookModel):
    action: str
    installation: InstallationData


class InstallationRepositoriesEventPayload(_WebhookModel):
    action: str
    installation: InstallationRef
    repositories_added: list[RepositoryData] = Field(default_factory=list)
    repositories_removed: list[RepositoryData] = Field(default_factory=list)


class ActorData(_WebhookModel):
    login: str | None = None


class WorkflowRunData(_WebhookModel):
    id: int
    run_attempt: int = 1
    workflow_id: int | None = None
    name: str | None = None
    head_branch: str | None = None
    head_sha: str | None = None
    event: str | None = None
    status: str | None = None
    conclusion: str | None = None
    run_started_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    html_url: str | None = None
    actor: ActorData | None = None


class WorkflowRunEventPayload(_WebhookModel):
    action: str
    workflow_run: WorkflowRunData
    repository: RepositoryRef
    installation: InstallationRef


class WorkflowStepData(_WebhookModel):
    number: int
    name: str
    status: str | None = None
    conclusion: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class WorkflowJobData(_WebhookModel):
    id: int
    run_id: int
    run_attempt: int = 1
    name: str
    status: str | None = None
    conclusion: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    runner_name: str | None = None
    runner_group_name: str | None = None
    labels: list[str] | None = None
    steps: list[WorkflowStepData] | None = None


class WorkflowJobEventPayload(_WebhookModel):
    action: str
    workflow_job: WorkflowJobData
    repository: RepositoryRef
    installation: InstallationRef
