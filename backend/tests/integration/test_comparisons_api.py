"""Integration tests for historical comparison on investigation reports."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    HistoricalComparison,
    InvestigationReport,
    OrganizationMember,
    OrganizationRole,
    UserSession,
    WorkflowLog,
    WorkflowRun,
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

            self.run_target = make_workflow_run(
                db, self.repo_a, github_run_id=9101, conclusion="failure"
            )
            self.run_target.duration_seconds = 180
            self.job_target = make_workflow_job(db, self.run_target)
            self.job_target.name = "test"
            self.job_target.conclusion = "failure"
            step = make_workflow_step(db, self.job_target, number=1)
            step.name = "Run tests"
            step.conclusion = "failure"

            self.run_success_main = make_workflow_run(
                db, self.repo_a, github_run_id=9001, conclusion="success"
            )
            self.run_success_main.duration_seconds = 60
            self.job_success_main = make_workflow_job(db, self.run_success_main)
            self.job_success_main.name = "test"
            self.job_success_main.conclusion = "success"

            self.run_failure = make_workflow_run(
                db, self.repo_a, github_run_id=9002, conclusion="failure"
            )
            self.run_failure.duration_seconds = 90
            self.job_failure = make_workflow_job(db, self.run_failure)
            self.job_failure.name = "test"
            self.job_failure.conclusion = "failure"

            self.run_success_other = make_workflow_run(
                db, self.repo_a, github_run_id=9005, conclusion="success"
            )
            self.run_success_other.head_branch = "feature"
            self.run_success_other.duration_seconds = 60
            self.job_success_other = make_workflow_job(db, self.run_success_other)
            self.job_success_other.name = "test"
            self.job_success_other.conclusion = "success"

            self.installation_b = make_installation(db, self.org_b)
            self.repo_b = make_repository(db, self.installation_b, owner="other")
            self.run_other_repo = make_workflow_run(
                db, self.repo_b, github_run_id=8000, conclusion="success"
            )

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


def _investigation_url(world: World) -> str:
    return f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_target.id}/investigation"


def _store_log(
    client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    job,
    content: bytes,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, job.github_job_id)] = content
    response = client.post(f"/api/v1/repositories/{world.repo_a.id}/jobs/{job.id}/log")
    assert response.status_code == 200, response.text


def _delete_runs(db_factory: sessionmaker[Session], runs: list[WorkflowRun]) -> None:
    with db_factory() as db:
        for run in runs:
            row = db.get(WorkflowRun, run.id)
            assert row is not None
            db.delete(row)
        db.commit()


def test_investigation_includes_previous_success_failure_and_same_branch_comparisons(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    _as(api_client, world)
    _store_log(
        api_client,
        world,
        github_app_client,
        world.job_target,
        b"FAILED tests/test_api.py::test_one\n",
    )
    _store_log(
        api_client,
        world,
        github_app_client,
        world.job_success_main,
        b"all tests passed\n",
    )
    _store_log(
        api_client,
        world,
        github_app_client,
        world.job_success_other,
        b"all tests passed\n",
    )
    _store_log(
        api_client,
        world,
        github_app_client,
        world.job_failure,
        b"The operation timed out after 300 seconds\n",
    )

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    comparisons = body["comparisons"]
    assert [item["comparison_type"] for item in comparisons] == [
        "previous_success",
        "previous_failure",
        "same_branch_success",
    ]
    by_type = {item["comparison_type"]: item for item in comparisons}
    assert by_type["previous_success"]["baseline_workflow_run_id"] == str(
        world.run_success_other.id
    )
    assert by_type["same_branch_success"]["baseline_workflow_run_id"] == str(
        world.run_success_main.id
    )
    assert by_type["previous_failure"]["baseline_workflow_run_id"] == str(world.run_failure.id)
    assert world.run_other_repo.id not in {item["baseline_workflow_run_id"] for item in comparisons}
    assert "Historical comparison: 3 earlier run(s) compared." in (body["summary"] or "")

    previous_success = by_type["previous_success"]
    assert "previous successful run #9005" in previous_success["summary"]
    assert previous_success["details"]["baseline"]["github_run_id"] == 9005
    assert previous_success["details"]["baseline"]["head_branch"] == "feature"
    assert previous_success["details"]["newly_failing_jobs"] == ["test"]
    assert previous_success["details"]["new_signal_kinds"] == ["test_failure"]
    assert previous_success["details"]["duration_ratio"] == 3.0
    assert previous_success["details"]["duration_anomaly"] is True
    assert previous_success["details"]["failed_steps"] == {
        "target": {"test": ["Run tests"]},
        "baseline": {},
    }
    assert previous_success["limitations"] is None

    previous_failure = by_type["previous_failure"]
    assert "previous failed run #9002" in previous_failure["summary"]
    assert previous_failure["details"]["baseline"]["conclusion"] == "failure"
    assert previous_failure["details"]["new_signal_kinds"] == ["test_failure"]
    assert previous_failure["details"]["resolved_signal_kinds"] == ["timeout"]
    assert previous_failure["details"]["duration_ratio"] == 2.0

    same_branch = by_type["same_branch_success"]
    assert "same-branch successful run #9001" in same_branch["summary"]
    assert same_branch["details"]["baseline"]["head_branch"] == "main"

    assert "test_one" not in json.dumps(body["comparisons"])
    assert "operation timed out" not in json.dumps(body["comparisons"])
    assert "storage_key" not in response.text

    fetched = api_client.get(_investigation_url(world))
    assert fetched.status_code == 200
    assert fetched.json()["comparisons"] == comparisons

    forced = api_client.post(_investigation_url(world), params={"force": "true"})
    assert forced.status_code == 200
    assert len(forced.json()["comparisons"]) == 3
    with db_factory() as db:
        report = db.scalar(
            select(InvestigationReport).where(
                InvestigationReport.workflow_run_id == world.run_target.id
            )
        )
        assert report is not None
        rows = list(
            db.scalars(
                select(HistoricalComparison).where(
                    HistoricalComparison.investigation_report_id == report.id
                )
            ).all()
        )
        assert len(rows) == 3


def test_same_branch_success_is_skipped_when_already_previous_success(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    _delete_runs(db_factory, [world.run_success_other, world.run_failure])
    _as(api_client, world)
    _store_log(
        api_client,
        world,
        github_app_client,
        world.job_success_main,
        b"all tests passed\n",
    )

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    comparisons = response.json()["comparisons"]
    assert len(comparisons) == 1
    assert comparisons[0]["comparison_type"] == "previous_success"
    assert comparisons[0]["baseline_workflow_run_id"] == str(world.run_success_main.id)


def test_no_baseline_returns_explicit_no_baseline_comparison(
    api_client: TestClient,
    world: World,
    db_factory: sessionmaker[Session],
) -> None:
    _delete_runs(
        db_factory,
        [world.run_success_main, world.run_failure, world.run_success_other],
    )
    _as(api_client, world)

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    body = response.json()
    assert "No earlier baseline run was available for comparison." in (body["summary"] or "")
    comparisons = body["comparisons"]
    assert len(comparisons) == 1
    comparison = comparisons[0]
    assert comparison["comparison_type"] == "previous_success"
    assert comparison["baseline_workflow_run_id"] is None
    assert comparison["details"] == {"baseline_available": False}
    assert "No earlier completed run" in comparison["summary"]
    assert "Historical comparison skipped" in comparison["limitations"]


def test_baseline_without_stored_logs_records_a_limitation(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _as(api_client, world)
    _store_log(
        api_client,
        world,
        github_app_client,
        world.job_target,
        b"FAILED tests/test_api.py::test_one\n",
    )

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    comparisons = response.json()["comparisons"]
    previous_success = next(
        item for item in comparisons if item["comparison_type"] == "previous_success"
    )
    assert "Baseline run has no stored logs; signal comparison is limited." in (
        previous_success["limitations"] or ""
    )
    assert previous_success["details"]["baseline_signal_kinds"] == {}
    assert previous_success["details"]["newly_failing_jobs"] == ["test"]


def test_expired_baseline_log_is_skipped_with_a_limitation(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    _delete_runs(db_factory, [world.run_success_other, world.run_failure])
    _as(api_client, world)
    _store_log(
        api_client,
        world,
        github_app_client,
        world.job_success_main,
        b"all tests passed\n",
    )
    with db_factory() as db:
        log = db.scalar(
            select(WorkflowLog).where(WorkflowLog.workflow_job_id == world.job_success_main.id)
        )
        assert log is not None
        log.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    response = api_client.post(_investigation_url(world))

    assert response.status_code == 200
    comparison = response.json()["comparisons"][0]
    assert "expired" in (comparison["limitations"] or "")
    assert comparison["details"]["baseline_signal_kinds"] == {}
