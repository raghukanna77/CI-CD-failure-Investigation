"""Tenant-scoped investigation queries.

Callers resolve the workflow run through the repository-scoped workflow
repository first, then use these helpers with that run's id.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.investigation import InvestigationJob, InvestigationReport, RootCauseHypothesis


def get_job_for_run(session: Session, run_id: uuid.UUID) -> InvestigationJob | None:
    return session.scalar(
        select(InvestigationJob).where(InvestigationJob.workflow_run_id == run_id)
    )


def get_report_for_run(session: Session, run_id: uuid.UUID) -> InvestigationReport | None:
    statement = (
        select(InvestigationReport)
        .where(InvestigationReport.workflow_run_id == run_id)
        .options(
            selectinload(InvestigationReport.classifications),
            selectinload(InvestigationReport.comparisons),
            selectinload(InvestigationReport.evidence),
            selectinload(InvestigationReport.hypotheses).selectinload(
                RootCauseHypothesis.evidence_links
            ),
        )
        .execution_options(populate_existing=True)
    )
    return session.scalar(statement)
