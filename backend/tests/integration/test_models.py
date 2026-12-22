"""Schema-level tests against real PostgreSQL.

These prove constraints, defaults and cascades are enforced by the database,
not only by Python. They are skipped when ``TEST_DATABASE_URL`` is unset.

Expected-failure blocks run inside a SAVEPOINT so the outer rollback
transaction stays usable for the rest of the test.
"""

from __future__ import annotations

import os
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import (
    ComparisonType,
    EvidenceItem,
    EvidenceSource,
    EvidenceType,
    FailureCategory,
    FailureClassification,
    HistoricalComparison,
    HypothesisEvidence,
    HypothesisRelationship,
    InvestigationJob,
    InvestigationStatus,
    RootCauseHypothesis,
    WebhookDelivery,
)
from tests.factories import (
    make_installation,
    make_investigation,
    make_organization,
    make_repository,
    make_user,
    make_workflow_job,
    make_workflow_run,
    make_workflow_step,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not configured"
)


def _expect_integrity_error(session: Session, statement) -> None:
    with pytest.raises(IntegrityError), session.begin_nested():
        statement()


def test_migration_created_every_model_table(db_session: Session) -> None:
    tables = set(inspect(db_session.get_bind()).get_table_names())
    expected = set(Base.metadata.tables)
    assert expected <= tables
    assert len(expected) == 20


def test_database_populates_uuid_and_timestamps(db_session: Session) -> None:
    user = make_user(db_session)
    db_session.refresh(user)
    assert isinstance(user.id, uuid.UUID)
    assert user.created_at is not None
    assert user.updated_at is not None
    assert user.created_at.tzinfo is not None


def test_enum_check_constraint_rejects_unknown_status(db_session: Session) -> None:
    delivery = WebhookDelivery(delivery_id="delivery-1", event_type="workflow_run", payload={})
    db_session.add(delivery)
    db_session.flush()

    _expect_integrity_error(
        db_session,
        lambda: db_session.execute(
            text("UPDATE webhook_deliveries SET status = 'bogus' WHERE id = :id"),
            {"id": delivery.id},
        ),
    )


def test_duplicate_webhook_delivery_is_rejected(db_session: Session) -> None:
    db_session.add(WebhookDelivery(delivery_id="dup", event_type="workflow_run", payload={}))
    db_session.flush()

    def add_duplicate() -> None:
        db_session.add(WebhookDelivery(delivery_id="dup", event_type="workflow_run", payload={}))
        db_session.flush()

    _expect_integrity_error(db_session, add_duplicate)


def test_duplicate_workflow_run_attempt_is_rejected(db_session: Session) -> None:
    user = make_user(db_session)
    org = make_organization(db_session, user)
    repo = make_repository(db_session, make_installation(db_session, org))
    make_workflow_run(db_session, repo, github_run_id=42)

    _expect_integrity_error(
        db_session, lambda: make_workflow_run(db_session, repo, github_run_id=42)
    )


def test_confidence_check_constraint_rejects_out_of_range(db_session: Session) -> None:
    user = make_user(db_session)
    org = make_organization(db_session, user)
    repo = make_repository(db_session, make_installation(db_session, org))
    run = make_workflow_run(db_session, repo)
    _, report = make_investigation(db_session, run)

    def add_invalid() -> None:
        db_session.add(
            FailureClassification(
                investigation_report_id=report.id,
                category=FailureCategory.UNKNOWN,
                confidence=Decimal("1.500"),
                rule_id="test",
                explanation="bad confidence",
            )
        )
        db_session.flush()

    _expect_integrity_error(db_session, add_invalid)


def test_deleting_workflow_run_cascades_to_children(db_session: Session) -> None:
    user = make_user(db_session)
    org = make_organization(db_session, user)
    repo = make_repository(db_session, make_installation(db_session, org))
    run = make_workflow_run(db_session, repo)
    job = make_workflow_job(db_session, run)
    step = make_workflow_step(db_session, job)
    investigation, report = make_investigation(db_session, run)
    db_session.add(
        FailureClassification(
            investigation_report_id=report.id,
            category=FailureCategory.UNKNOWN,
            confidence=Decimal("0.500"),
            rule_id="test",
            explanation="x",
        )
    )
    db_session.flush()
    ids = {
        "run": run.id,
        "job": job.id,
        "step": step.id,
        "job_row": investigation.id,
        "report": report.id,
    }

    db_session.delete(run)
    db_session.flush()
    db_session.expire_all()

    assert db_session.get(type(run), ids["run"]) is None
    assert db_session.get(type(job), ids["job"]) is None
    assert db_session.get(type(step), ids["step"]) is None
    assert db_session.get(type(investigation), ids["job_row"]) is None
    assert db_session.get(type(report), ids["report"]) is None


def test_hypothesis_evidence_links_support_and_contradict(db_session: Session) -> None:
    user = make_user(db_session)
    org = make_organization(db_session, user)
    repo = make_repository(db_session, make_installation(db_session, org))
    run = make_workflow_run(db_session, repo)
    _, report = make_investigation(db_session, run)
    evidence = EvidenceItem(
        investigation_report_id=report.id,
        source_type=EvidenceSource.LOG,
        evidence_type=EvidenceType.ERROR_MESSAGE,
        message="npm ERR! 404",
        relevance=Decimal("0.900"),
    )
    hypothesis = RootCauseHypothesis(
        investigation_report_id=report.id,
        rank=1,
        category=FailureCategory.DEPENDENCY_INSTALLATION,
        description="Package version unavailable",
        confidence=Decimal("0.700"),
    )
    db_session.add_all([evidence, hypothesis])
    db_session.flush()

    db_session.add_all(
        [
            HypothesisEvidence(
                hypothesis_id=hypothesis.id,
                evidence_id=evidence.id,
                link_type=HypothesisRelationship.SUPPORTS,
            ),
            HypothesisEvidence(
                hypothesis_id=hypothesis.id,
                evidence_id=evidence.id,
                link_type=HypothesisRelationship.CONTRADICTS,
            ),
        ]
    )
    db_session.flush()

    links = db_session.query(HypothesisEvidence).all()
    assert {link.link_type for link in links} == {
        HypothesisRelationship.SUPPORTS,
        HypothesisRelationship.CONTRADICTS,
    }

    db_session.add(
        HistoricalComparison(
            investigation_report_id=report.id,
            baseline_workflow_run_id=run.id,
            comparison_type=ComparisonType.PREVIOUS_SUCCESS,
            summary="No prior success",
        )
    )
    db_session.flush()
    assert db_session.query(HistoricalComparison).count() == 1


def test_investigation_defaults_to_pending_and_is_unique_per_run(
    db_session: Session,
) -> None:
    user = make_user(db_session)
    org = make_organization(db_session, user)
    repo = make_repository(db_session, make_installation(db_session, org))
    run = make_workflow_run(db_session, repo)
    job, _ = make_investigation(db_session, run)
    db_session.refresh(job)
    assert job.status == InvestigationStatus.PENDING
    assert job.attempt == 0
    assert job.max_attempts == 3

    def add_duplicate() -> None:
        db_session.add(InvestigationJob(workflow_run_id=run.id))
        db_session.flush()

    _expect_integrity_error(db_session, add_duplicate)
