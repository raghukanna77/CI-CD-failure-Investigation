"""Integration tests for deterministic investigation classification."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    FailureCategory,
    FailureClassification,
    InvestigationJob,
    InvestigationReport,
    InvestigationStatus,
    OrganizationMember,
    OrganizationRole,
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
            self.run_a = make_workflow_run(db, self.repo_a, github_run_id=9101)
            self.job_a = make_workflow_job(db, self.run_a)

            self.installation_b = make_installation(db, self.org_b)
            self.repo_b = make_repository(db, self.installation_b, owner="other")
            self.run_b = make_workflow_run(db, self.repo_b, github_run_id=9102)
            self.job_b = make_workflow_job(db, self.run_b)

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


def _as(client: TestClient, world: World, login: str) -> TestClient:
    client.cookies.set(SESSION_COOKIE, world.tokens[login], path="/")
    csrf = client.get("/api/v1/auth/csrf")
    assert csrf.status_code == 204
    client.headers["X-CSRF-Token"] = csrf.headers["x-csrf-token"]
    return client


def _investigation_url(world: World, run_id=None) -> str:
    return f"/api/v1/repositories/{world.repo_a.id}/runs/{run_id or world.run_a.id}/investigation"


def _job_log_url(world: World) -> str:
    return f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"


def test_classify_run_without_logs_persists_unknown_report_and_is_idempotent(
    api_client: TestClient,
    world: World,
    db_factory: sessionmaker[Session],
) -> None:
    _as(api_client, world, "alice")
    assert api_client.get(_investigation_url(world)).status_code == 404

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert body["primary_category"] == FailureCategory.UNKNOWN.value
    assert body["overall_confidence"] <= 0.1
    assert body["engine_version"] == "1"
    assert body["workflow_run_id"] == str(world.run_a.id)
    assert len(body["classifications"]) == 1
    classification = body["classifications"][0]
    assert classification["category"] == FailureCategory.UNKNOWN.value
    assert classification["rule_id"] == "failure.unknown.no_logs.v1"
    assert classification["is_primary"] is True
    assert "No stored log" in (body["summary"] or "")
    assert "storage_key" not in body
    assert "workflow_jobs" not in body

    with db_factory() as db:
        job = db.scalar(
            select(InvestigationJob).where(InvestigationJob.workflow_run_id == world.run_a.id)
        )
        assert job is not None
        assert job.status == InvestigationStatus.COMPLETED
        assert job.attempt == 1
        report = db.scalar(
            select(InvestigationReport).where(InvestigationReport.workflow_run_id == world.run_a.id)
        )
        assert report is not None
        assert report.primary_category == FailureCategory.UNKNOWN
        rows = list(
            db.scalars(
                select(FailureClassification).where(
                    FailureClassification.investigation_report_id == report.id
                )
            ).all()
        )
        assert len(rows) == 1

    second = api_client.get(_investigation_url(world))
    assert second.status_code == 200
    assert second.json()["id"] == body["id"]

    forced = api_client.post(_investigation_url(world), params={"force": "true"})
    assert forced.status_code == 200
    assert forced.json()["id"] == body["id"]
    assert len(forced.json()["classifications"]) == 1
    with db_factory() as db:
        job = db.scalar(
            select(InvestigationJob).where(InvestigationJob.workflow_run_id == world.run_a.id)
        )
        assert job is not None
        assert job.attempt == 2
        assert job.status == InvestigationStatus.COMPLETED


def test_classify_run_from_stored_log_returns_unit_test_classification(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        b"2026-01-01T10:00:00Z ##[group]Run tests\n"
        b"2026-01-01T10:00:01Z FAILED tests/test_api.py::test_super_secret_name\n"
        b"2026-01-01T10:00:02Z ##[error]Process completed with exit code 1.\n"
        b"2026-01-01T10:00:03Z ##[endgroup]\n"
    )
    _as(api_client, world, "alice")
    assert api_client.post(_job_log_url(world)).status_code == 200

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert body["primary_category"] == FailureCategory.UNIT_TEST.value
    assert 0.65 <= body["overall_confidence"] <= 0.95
    classification = body["classifications"][0]
    assert classification["category"] == FailureCategory.UNIT_TEST.value
    assert classification["rule_id"] == "failure.unit_test.assertion.v1"
    assert classification["is_primary"] is True
    assert "line(s) 2" in classification["explanation"]
    assert "test_super_secret_name" not in classification["explanation"]
    assert "FAILED" not in classification["explanation"]
    hypothesis = body["hypotheses"][0]
    assert "test_super_secret_name" not in hypothesis["description"]
    assert "FAILED" not in hypothesis["description"]
    assert any("test_super_secret_name" in item["message"] for item in body["evidence"])
    assert "storage_key" not in response.text

    with db_factory() as db:
        report = db.scalar(
            select(InvestigationReport).where(InvestigationReport.workflow_run_id == world.run_a.id)
        )
        assert report is not None
        rows = list(
            db.scalars(
                select(FailureClassification).where(
                    FailureClassification.investigation_report_id == report.id
                )
            ).all()
        )
        assert len(rows) == 1
        assert rows[0].category == FailureCategory.UNIT_TEST
        assert rows[0].is_primary is True
        assert 0 <= float(rows[0].confidence) <= 1


def test_investigation_endpoints_enforce_auth_rbac_and_tenant_scope(
    api_client: TestClient,
    world: World,
) -> None:
    url = _investigation_url(world)
    assert api_client.get(url).status_code == 401
    assert api_client.post(url).status_code == 401

    _as(api_client, world, "alice")
    assert api_client.post(url).status_code == 200

    _as(api_client, world, "viewer")
    assert api_client.get(url).status_code == 200
    assert api_client.post(url).status_code == 403

    _as(api_client, world, "bob")
    assert api_client.get(url).status_code == 404
    assert api_client.post(url).status_code == 404
    assert (
        api_client.get(
            f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_b.id}/investigation"
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_b.id}/investigation"
        ).status_code
        == 404
    )


def test_classify_run_uses_timeout_metadata_without_logs(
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

    _as(api_client, world, "alice")
    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert body["primary_category"] == FailureCategory.TIMEOUT.value
    assert body["overall_confidence"] >= 0.75
    assert [item["category"] for item in body["classifications"]] == [FailureCategory.TIMEOUT.value]


def test_expired_log_is_skipped_and_noted(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        b"FAILED tests/test_api.py::test_one\n"
    )
    _as(api_client, world, "alice")
    assert api_client.post(_job_log_url(world)).status_code == 200

    with db_factory() as db:
        log = db.scalar(select(WorkflowLog).where(WorkflowLog.workflow_job_id == world.job_a.id))
        assert log is not None
        log.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert body["primary_category"] == FailureCategory.UNKNOWN.value
    assert "expired" in (body["summary"] or "")
    assert "No stored log was available for 1 job(s)." in (body["summary"] or "")


def test_force_reclassification_replaces_classifications(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    key = (world.repo_a.full_name, world.job_a.github_job_id)
    github_app_client.job_logs[key] = b"FAILED tests/test_api.py::test_one\n"
    _as(api_client, world, "alice")
    assert api_client.post(_job_log_url(world)).status_code == 200
    first = api_client.post(_investigation_url(world))
    assert first.status_code == 200
    assert first.json()["primary_category"] == FailureCategory.UNIT_TEST.value
    report_id = first.json()["id"]

    github_app_client.job_logs[key] = b"The operation timed out after 300 seconds\n"
    assert api_client.post(_job_log_url(world), params={"force": "true"}).status_code == 200
    second = api_client.post(_investigation_url(world), params={"force": "true"})

    assert second.status_code == 200
    body = second.json()
    assert body["id"] == report_id
    assert body["primary_category"] == FailureCategory.TIMEOUT.value
    assert [item["category"] for item in body["classifications"]] == [FailureCategory.TIMEOUT.value]

    with db_factory() as db:
        rows = list(
            db.scalars(
                select(FailureClassification).where(
                    FailureClassification.investigation_report_id == body["id"]
                )
            ).all()
        )
        assert len(rows) == 1
        assert rows[0].category == FailureCategory.TIMEOUT
        job = db.scalar(
            select(InvestigationJob).where(InvestigationJob.workflow_run_id == world.run_a.id)
        )
        assert job is not None
        assert job.attempt == 2
