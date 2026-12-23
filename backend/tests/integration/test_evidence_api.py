"""Integration tests for persisted evidence and root-cause hypotheses."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    EvidenceItem,
    HypothesisEvidence,
    InvestigationReport,
    OrganizationMember,
    OrganizationRole,
    RootCauseHypothesis,
    UserSession,
    WorkflowJob,
    WorkflowLog,
)
from app.security.tokens import generate_token, hash_token
from tests.factories import (
    make_installation,
    make_organization,
    make_repository,
    make_user,
    make_workflow_job,
    make_workflow_run,
    make_workflow_step,
)
from tests.fakes import FakeGitHubAppClient

SESSION_COOKIE = "cifi_session"


class World:
    def __init__(
        self, db_factory: sessionmaker[Session], github_app_client: FakeGitHubAppClient
    ) -> None:
        self.db_factory = db_factory
        with db_factory() as db:
            self.alice = make_user(db, "alice")
            self.viewer = make_user(db, "viewer")
            self.bob = make_user(db, "bob")
            self.org_a = make_organization(db, self.alice)
            db.add(
                OrganizationMember(
                    organization_id=self.org_a.id,
                    user_id=self.viewer.id,
                    role=OrganizationRole.VIEWER,
                )
            )
            db.flush()
            self.org_b = make_organization(db, self.bob)

            self.installation_a = make_installation(db, self.org_a)
            self.repo_a = make_repository(db, self.installation_a, owner="acme")
            self.run_a = make_workflow_run(db, self.repo_a, github_run_id=9201)
            self.job_a = make_workflow_job(db, self.run_a)
            self.job_a.name = "test"
            self.job_a.conclusion = "failure"
            self.step_a = make_workflow_step(db, self.job_a, number=1)
            self.step_a.name = "Run tests"
            self.step_a.conclusion = "failure"

            self.installation_b = make_installation(db, self.org_b)
            self.repo_b = make_repository(db, self.installation_b, owner="other")
            self.run_b = make_workflow_run(db, self.repo_b, github_run_id=9202)

            self.tokens = {
                user.login: self._session(db, user) for user in (self.alice, self.viewer, self.bob)
            }
            db.commit()

        github_app_client.add_installation(self.installation_a.installation_id)
        github_app_client.add_installation(self.installation_b.installation_id)

    @staticmethod
    def _session(db: Session, user) -> str:
        raw = generate_token()
        db.add(
            UserSession(
                user_id=user.id,
                token_hash=hash_token(raw),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        return raw


@pytest.fixture
def world(db_factory: sessionmaker[Session], github_app_client: FakeGitHubAppClient) -> World:
    return World(db_factory, github_app_client)


def _as(client: TestClient, world: World, login: str = "alice") -> TestClient:
    client.cookies.set(SESSION_COOKIE, world.tokens[login], path="/")
    csrf = client.get("/api/v1/auth/csrf")
    assert csrf.status_code == 204
    client.headers["X-CSRF-Token"] = csrf.headers["x-csrf-token"]
    return client


def _investigation_url(world: World, run_id=None) -> str:
    return f"/api/v1/repositories/{world.repo_a.id}/runs/{run_id or world.run_a.id}/investigation"


def _job_log_url(world: World) -> str:
    return f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"


def _store_log(
    client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    content: bytes,
) -> None:
    _as(client, world)
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = content
    response = client.post(_job_log_url(world))
    assert response.status_code == 200, response.text


def _counts(db_factory: sessionmaker[Session], report_id: str) -> tuple[int, int, int]:
    with db_factory() as db:
        report = db.get(InvestigationReport, uuid.UUID(report_id))
        assert report is not None
        evidence = list(
            db.scalars(
                select(EvidenceItem).where(EvidenceItem.investigation_report_id == report.id)
            ).all()
        )
        hypotheses = list(
            db.scalars(
                select(RootCauseHypothesis).where(
                    RootCauseHypothesis.investigation_report_id == report.id
                )
            ).all()
        )
        hypothesis_ids = [item.id for item in hypotheses]
        links = (
            list(
                db.scalars(
                    select(HypothesisEvidence).where(
                        HypothesisEvidence.hypothesis_id.in_(hypothesis_ids)
                    )
                ).all()
            )
            if hypothesis_ids
            else []
        )
        return len(evidence), len(hypotheses), len(links)


def test_investigation_persists_and_returns_evidence_and_hypotheses_from_stored_log(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    _store_log(
        api_client,
        world,
        github_app_client,
        b"FAILED tests/test_api.py::test_super_secret_name\n",
    )
    _as(api_client, world)

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert body["primary_category"] == "unit_test"
    classification = body["classifications"][0]
    assert classification["confidence"] == body["overall_confidence"]

    evidence = body["evidence"]
    assert len(evidence) == 2
    log_evidence = next(item for item in evidence if item["source_type"] == "log")
    assert log_evidence["evidence_type"] == "error_message"
    assert log_evidence["workflow_job_id"] == str(world.job_a.id)
    assert log_evidence["workflow_step_id"] is None
    assert log_evidence["line_start"] == 1
    assert log_evidence["line_end"] == 1
    assert log_evidence["message"] == "FAILED tests/test_api.py::test_super_secret_name"
    assert log_evidence["relevance"] == classification["confidence"]
    assert "workflow_log_id" not in log_evidence

    step_evidence = next(item for item in evidence if item["source_type"] == "metadata")
    assert step_evidence["evidence_type"] == "failed_step"
    assert step_evidence["workflow_job_id"] == str(world.job_a.id)
    assert step_evidence["workflow_step_id"] == str(world.step_a.id)
    assert step_evidence["line_start"] is None
    assert step_evidence["message"] == "Job 'test' step 1 'Run tests' concluded with 'failure'."
    assert step_evidence["relevance"] == 0.5
    assert evidence[0]["relevance"] >= evidence[1]["relevance"]

    hypotheses = body["hypotheses"]
    assert len(hypotheses) == 1
    hypothesis = hypotheses[0]
    assert hypothesis["rank"] == 1
    assert hypothesis["category"] == "unit_test"
    assert hypothesis["confidence"] == classification["confidence"]
    assert "unit tests failed" in hypothesis["description"]
    assert "test_super_secret_name" not in hypothesis["description"]
    assert "FAILED" not in hypothesis["description"]
    assert hypothesis["uncertainty_note"] is not None
    assert "moderate" in hypothesis["uncertainty_note"]
    assert hypothesis["recommended_next_step"] is not None
    evidence_ids = {item["id"] for item in evidence}
    linked_ids = {link["evidence_id"] for link in hypothesis["evidence"]}
    assert linked_ids == evidence_ids
    assert {link["relationship"] for link in hypothesis["evidence"]} == {"supports"}
    assert "storage_key" not in response.text
    assert "storage_key" not in hypothesis["description"]

    fetched = api_client.get(_investigation_url(world))
    assert fetched.status_code == 200
    assert fetched.json()["evidence"] == evidence
    assert fetched.json()["hypotheses"] == hypotheses

    assert _counts(db_factory, body["id"]) == (2, 1, 2)
    with db_factory() as db:
        log_row = db.scalar(
            select(EvidenceItem).where(EvidenceItem.id == uuid.UUID(log_evidence["id"]))
        )
        assert log_row is not None
        assert log_row.workflow_log_id is not None
        step_row = db.scalar(
            select(EvidenceItem).where(EvidenceItem.id == uuid.UUID(step_evidence["id"]))
        )
        assert step_row is not None
        assert step_row.workflow_log_id is None
        report = db.get(InvestigationReport, uuid.UUID(body["id"]))
        assert report is not None
        assert report.generated_at is not None

    _as(api_client, world, "viewer")
    viewer_response = api_client.get(_investigation_url(world))
    assert viewer_response.status_code == 200
    assert viewer_response.json()["hypotheses"][0]["category"] == "unit_test"

    _as(api_client, world, "bob")
    assert api_client.get(_investigation_url(world)).status_code == 404
    assert api_client.post(_investigation_url(world)).status_code == 404


def test_forced_reclassification_replaces_evidence_and_hypotheses(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    _store_log(
        api_client,
        world,
        github_app_client,
        b"FAILED tests/test_api.py::test_one\n",
    )
    _as(api_client, world)
    first = api_client.post(_investigation_url(world))
    assert first.status_code == 200
    first_body = first.json()
    old_evidence_ids = {item["id"] for item in first_body["evidence"]}
    old_hypothesis_ids = {item["id"] for item in first_body["hypotheses"]}
    assert first_body["hypotheses"][0]["category"] == "unit_test"

    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        b"The operation timed out after 300 seconds\n"
    )
    assert api_client.post(_job_log_url(world), params={"force": "true"}).status_code == 200
    second = api_client.post(_investigation_url(world), params={"force": "true"})

    assert second.status_code == 200
    body = second.json()
    assert body["id"] == first_body["id"]
    assert body["primary_category"] == "timeout"
    new_evidence_ids = {item["id"] for item in body["evidence"]}
    assert new_evidence_ids.isdisjoint(old_evidence_ids)
    assert {item["id"] for item in body["hypotheses"]}.isdisjoint(old_hypothesis_ids)
    log_evidence = next(item for item in body["evidence"] if item["source_type"] == "log")
    assert log_evidence["message"] == "The operation timed out after 300 seconds"
    hypothesis = body["hypotheses"][0]
    assert hypothesis["category"] == "timeout"
    assert "time limit" in hypothesis["description"]
    assert "operation timed out" not in hypothesis["description"]
    assert _counts(db_factory, body["id"]) == (2, 1, 2)


def test_metadata_timeout_without_logs_persists_metadata_evidence_and_hypothesis(
    api_client: TestClient,
    world: World,
    db_factory: sessionmaker[Session],
) -> None:
    with db_factory() as db:
        run = db.get(type(world.run_a), world.run_a.id)
        job = db.get(WorkflowJob, world.job_a.id)
        assert run is not None and job is not None
        run.conclusion = "timed_out"
        job.conclusion = "timed_out"
        db.commit()
    _as(api_client, world)

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert body["primary_category"] == "timeout"
    evidence = body["evidence"]
    assert any(
        item["source_type"] == "metadata"
        and item["evidence_type"] == "other"
        and item["message"] == "Job 'test' conclusion was timed_out."
        and item["line_start"] is None
        for item in evidence
    )
    assert any(item["evidence_type"] == "failed_step" for item in evidence)
    hypothesis = body["hypotheses"][0]
    assert hypothesis["category"] == "timeout"
    assert hypothesis["uncertainty_note"] is not None
    assert "No stored log was available for 1 job(s)." in hypothesis["uncertainty_note"]
    assert {link["evidence_id"] for link in hypothesis["evidence"]} == {
        item["id"] for item in evidence
    }


def test_unknown_report_without_logs_persists_unknown_hypothesis_and_metadata_link(
    api_client: TestClient,
    world: World,
) -> None:
    _as(api_client, world)

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert body["primary_category"] == "unknown"
    assert len(body["evidence"]) == 1
    assert body["evidence"][0]["evidence_type"] == "failed_step"
    hypothesis = body["hypotheses"][0]
    assert hypothesis["category"] == "unknown"
    assert "No deterministic root cause" in hypothesis["description"]
    assert hypothesis["uncertainty_note"] is not None
    assert "No stored log was available for 1 job(s)." in hypothesis["uncertainty_note"]
    assert "Confidence is low" in hypothesis["uncertainty_note"]
    assert hypothesis["recommended_next_step"] is not None
    assert "Collect complete job logs" in hypothesis["recommended_next_step"]
    assert hypothesis["evidence"] == [
        {"evidence_id": body["evidence"][0]["id"], "relationship": "supports"}
    ]


def test_expired_log_is_skipped_and_only_metadata_evidence_is_persisted(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    _store_log(
        api_client,
        world,
        github_app_client,
        b"FAILED tests/test_api.py::test_one\n",
    )
    with db_factory() as db:
        log = db.scalar(select(WorkflowLog).where(WorkflowLog.workflow_job_id == world.job_a.id))
        assert log is not None
        log.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    _as(api_client, world)

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert body["primary_category"] == "unknown"
    assert [item["evidence_type"] for item in body["evidence"]] == ["failed_step"]
    hypothesis = body["hypotheses"][0]
    assert hypothesis["category"] == "unknown"
    assert hypothesis["uncertainty_note"] is not None
    assert "1 stored log(s) had expired and were not parsed." in hypothesis["uncertainty_note"]
    assert "Confidence is low" in hypothesis["uncertainty_note"]
    assert "test_one" not in response.text


def test_startup_failure_metadata_produces_build_configuration_hypothesis(
    api_client: TestClient,
    world: World,
    db_factory: sessionmaker[Session],
) -> None:
    with db_factory() as db:
        run = db.get(type(world.run_a), world.run_a.id)
        job = db.get(WorkflowJob, world.job_a.id)
        assert run is not None and job is not None
        run.conclusion = "startup_failure"
        job.conclusion = "startup_failure"
        db.commit()
    _as(api_client, world)

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert body["primary_category"] == "build_configuration"
    assert any(
        item["source_type"] == "metadata"
        and item["message"] == "Job 'test' conclusion was startup_failure."
        for item in body["evidence"]
    )
    hypothesis = body["hypotheses"][0]
    assert hypothesis["category"] == "build_configuration"
    assert "build or workflow configuration" in hypothesis["description"]
