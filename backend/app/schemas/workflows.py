"""Workflow run, job and log API schemas.

Storage keys, raw storage locations and anything secret-shaped are deliberately
absent. Log content is always the redacted artifact that was stored, never the
raw GitHub response.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class WorkflowStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    number: int
    name: str
    status: str | None
    conclusion: str | None
    started_at: datetime | None
    completed_at: datetime | None


class WorkflowLogMetadataOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    size_bytes: int | None
    sha256: str | None
    redaction_version: str | None
    content_type: str
    is_truncated: bool
    fetched_at: datetime | None
    expires_at: datetime | None


class WorkflowLogContentOut(WorkflowLogMetadataOut):
    content: str
    content_truncated: bool


class LogSignalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    line_number: int
    excerpt: str
    section: str | None
    exit_code: int | None
    timestamp: datetime | None


class ParsedLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    line_count: int
    truncated: bool
    signals_truncated: bool
    sections: list[str]
    signals: list[LogSignalOut]
    error_count: int
    warning_count: int
    exit_codes: list[int]
    first_signal_line: int | None


class WorkflowJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    github_job_id: int
    name: str
    status: str | None
    conclusion: str | None
    started_at: datetime | None
    completed_at: datetime | None
    runner_name: str | None
    runner_group_name: str | None
    labels: list[str] | None
    steps: list[WorkflowStepOut]
    log: WorkflowLogMetadataOut | None


class WorkflowRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    github_run_id: int
    workflow_id: int | None
    workflow_name: str | None
    head_branch: str | None
    head_sha: str | None
    event: str | None
    status: str | None
    conclusion: str | None
    run_attempt: int
    run_started_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    duration_seconds: int | None
    html_url: str | None
    actor_login: str | None
    created_at: datetime
    updated_at: datetime


class WorkflowRunDetailOut(WorkflowRunOut):
    jobs: list[WorkflowJobOut]


class RunSyncOut(BaseModel):
    runs_synced: int
    jobs_synced: int


class LogFetchOut(BaseModel):
    stored: int
    skipped: int
    failed: int
