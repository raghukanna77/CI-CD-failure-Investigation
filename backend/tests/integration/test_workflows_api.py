"""Integration tests for workflow runs, jobs, log retrieval and redaction."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.exceptions import LogExpiredError, LogTooLargeError, UpstreamServiceError
from app.models import (
    GithubInstallation,
    OrganizationMember,
    OrganizationRole,
    Repository,
    UserSession,
    WorkflowJob,
    WorkflowLog,
    WorkflowRun,
)
from app.security.tokens import generate_token, hash_token
from app.services.workflow_logs import (
    fetch_job_log,
    purge_expired_logs,
    read_job_log,
)
from app.storage.logs import LocalLogStorage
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
GITHUB_SECRET = "ghp_" + "a" * 36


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
            self.run_a = make_workflow_run(db, self.repo_a, github_run_id=9001)
            self.job_a = make_workflow_job(db, self.run_a)
            self.step_a = make_workflow_step(db, self.job_a, number=1)

            self.installation_b = make_installation(db, self.org_b)
            self.repo_b = make_repository(db, self.installation_b, owner="other")
            self.run_b = make_workflow_run(db, self.repo_b, github_run_id=9002)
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


def _run_payload(**overrides) -> dict:
    payload = {
        "id": 9001,
        "run_attempt": 1,
        "workflow_id": 55,
        "name": "CI",
        "head_branch": "main",
        "head_sha": "b" * 40,
        "event": "push",
        "status": "completed",
        "conclusion": "failure",
        "run_started_at": "2026-01-01T10:00:00Z",
        "created_at": "2026-01-01T09:59:00Z",
        "updated_at": "2026-01-01T10:05:00Z",
        "html_url": "https://github.com/acme/repo/actions/runs/9001",
        "actor": {"login": "octocat"},
    }
    payload.update(overrides)
    return payload


def _job_payload(job: WorkflowJob, **overrides) -> dict:
    payload = {
        "id": job.github_job_id,
        "run_id": 9001,
        "run_attempt": 1,
        "name": "build",
        "status": "completed",
        "conclusion": "failure",
        "started_at": "2026-01-01T10:00:10Z",
        "completed_at": "2026-01-01T10:04:00Z",
        "runner_name": "ubuntu-latest-1",
        "runner_group_name": "Default",
        "labels": ["ubuntu-latest"],
        "steps": [
            {
                "number": 1,
                "name": "Checkout",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-01-01T10:00:11Z",
                "completed_at": "2026-01-01T10:00:20Z",
            },
            {
                "number": 2,
                "name": "Test",
                "status": "completed",
                "conclusion": "failure",
                "started_at": "2026-01-01T10:00:21Z",
                "completed_at": "2026-01-01T10:03:59Z",
            },
        ],
    }
    payload.update(overrides)
    return payload


# --- tenant scoping and RBAC ------------------------------------------------


def test_runs_and_logs_require_authentication(api_client: TestClient, world: World) -> None:
    assert api_client.get(f"/api/v1/repositories/{world.repo_a.id}/runs").status_code == 401
    assert (
        api_client.get(f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_a.id}").status_code
        == 401
    )
    assert (
        api_client.get(
            f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"
        ).status_code
        == 401
    )
    assert api_client.post(f"/api/v1/repositories/{world.repo_a.id}/runs/sync").status_code == 401


def test_viewer_can_list_and_read_runs(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "viewer")

    listed = api_client.get(f"/api/v1/repositories/{world.repo_a.id}/runs")
    assert listed.status_code == 200
    assert [run["github_run_id"] for run in listed.json()] == [9001]

    detail = api_client.get(f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_a.id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["github_run_id"] == 9001
    assert [job["github_job_id"] for job in body["jobs"]] == [world.job_a.github_job_id]
    assert [step["number"] for step in body["jobs"][0]["steps"]] == [1]
    assert body["jobs"][0]["log"] is None


def test_cross_tenant_run_and_job_access_returns_404(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")

    # Alice cannot see Bob's repository runs even by using her own repo id with
    # Bob's run id, nor by addressing Bob's repository directly.
    assert (
        api_client.get(f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_b.id}").status_code
        == 404
    )
    assert api_client.get(f"/api/v1/repositories/{world.repo_b.id}/runs").status_code == 404
    assert (
        api_client.get(
            f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_b.id}/log"
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_b.id}/log"
        ).status_code
        == 404
    )
    assert api_client.post(f"/api/v1/repositories/{world.repo_b.id}/runs/sync").status_code == 404


def test_viewer_cannot_sync_or_fetch_logs(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "viewer")

    assert api_client.post(f"/api/v1/repositories/{world.repo_a.id}/runs/sync").status_code == 403
    assert (
        api_client.post(
            f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_a.id}/logs"
        ).status_code
        == 403
    )
    assert (
        api_client.post(
            f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"
        ).status_code
        == 403
    )


# --- run sync ---------------------------------------------------------------


def test_sync_pulls_runs_jobs_and_steps_from_github(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
) -> None:
    github_app_client.workflow_runs[world.repo_a.full_name] = [_run_payload()]
    github_app_client.run_jobs[(world.repo_a.full_name, 9001, 1)] = [_job_payload(world.job_a)]
    _as(api_client, world, "alice")

    response = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/runs/sync")

    assert response.status_code == 200
    assert response.json() == {"runs_synced": 1, "jobs_synced": 1}

    detail = api_client.get(f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_a.id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["workflow_name"] == "CI"
    assert body["head_sha"] == "b" * 40
    assert body["duration_seconds"] == 300
    job = body["jobs"][0]
    assert job["runner_name"] == "ubuntu-latest-1"
    assert [step["name"] for step in job["steps"]] == ["Checkout", "Test"]
    assert [step["conclusion"] for step in job["steps"]] == ["success", "failure"]


def test_sync_ignores_jobs_from_a_different_attempt(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
) -> None:
    github_app_client.workflow_runs[world.repo_a.full_name] = [_run_payload()]
    github_app_client.run_jobs[(world.repo_a.full_name, 9001, 1)] = [
        _job_payload(world.job_a, run_attempt=2, id=777)
    ]
    _as(api_client, world, "alice")

    response = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/runs/sync")

    assert response.status_code == 200
    assert response.json() == {"runs_synced": 1, "jobs_synced": 0}


def test_sync_rejects_malformed_upstream_payload(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
) -> None:
    github_app_client.workflow_runs[world.repo_a.full_name] = [{"name": "missing id"}]
    _as(api_client, world, "alice")

    response = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/runs/sync")

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "upstream_error"


def test_sync_rejects_suspended_installation(
    api_client: TestClient,
    world: World,
    db_factory: sessionmaker[Session],
) -> None:
    with db_factory() as db:
        installation = db.get(GithubInstallation, world.installation_a.id)
        assert installation is not None
        installation.suspended_at = datetime.now(UTC)
        db.commit()
    _as(api_client, world, "alice")

    response = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/runs/sync")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


# --- log retrieval, redaction and storage -----------------------------------


def test_fetch_job_log_redacts_before_storage_and_reads_back(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    api_settings: Settings,
) -> None:
    raw = (
        "\x1b[31mAuthorization: Bearer abcdefghijklmnop\x1b[0m\n"
        f"token {GITHUB_SECRET}\n"
        "tests passed\n"
    ).encode()
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = raw
    _as(api_client, world, "alice")

    fetched = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log")
    assert fetched.status_code == 200
    metadata = fetched.json()
    assert metadata["redaction_version"] == "1"
    assert metadata["content_type"] == "text/plain"
    assert metadata["is_truncated"] is False
    assert metadata["size_bytes"] > 0
    assert len(metadata["sha256"]) == 64
    assert metadata["fetched_at"] is not None
    assert metadata["expires_at"] is not None
    assert "storage_key" not in metadata
    assert "content" not in metadata

    # Stored artifact on disk must already be redacted and ANSI-free.
    root = api_settings.log_storage_local_root
    artifacts = list(root.rglob("*.log"))
    assert len(artifacts) == 1
    stored = artifacts[0].read_text()
    assert GITHUB_SECRET not in stored
    assert "abcdefghijklmnop" not in stored
    assert "\x1b" not in stored
    assert "tests passed" in stored

    read = api_client.get(f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log")
    assert read.status_code == 200
    body = read.json()
    assert body["content"] == stored
    assert body["content_truncated"] is False
    assert "storage_key" not in body
    assert GITHUB_SECRET not in body["content"]


def test_fetch_job_log_is_idempotent_unless_forced(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = b"first\n"
    _as(api_client, world, "alice")
    url = f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"

    assert api_client.post(url).status_code == 200
    assert api_client.post(url).status_code == 200
    assert len(github_app_client.log_downloads) == 1

    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = b"second\n"
    assert api_client.post(f"{url}?force=true").status_code == 200
    assert len(github_app_client.log_downloads) == 2
    content = api_client.get(url).json()["content"]
    assert content == "second\n"


def test_read_log_returns_404_when_not_fetched(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.get(f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log")
    assert response.status_code == 404


def test_fetch_run_logs_fetches_only_failed_completed_jobs(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    with db_factory() as db:
        run = db.get(WorkflowRun, world.run_a.id)
        assert run is not None
        passed_job = make_workflow_job(db, run)
        passed_job.conclusion = "success"
        passed_job.status = "completed"
        running_job = make_workflow_job(db, run)
        running_job.conclusion = None
        running_job.status = "in_progress"
        db.commit()
        passed_id = passed_job.github_job_id
        running_id = running_job.github_job_id

    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        b"failed log\n"
    )
    github_app_client.job_logs[(world.repo_a.full_name, passed_id)] = b"passed log\n"
    github_app_client.job_logs[(world.repo_a.full_name, running_id)] = b"running log\n"
    _as(api_client, world, "alice")

    response = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_a.id}/logs")

    assert response.status_code == 200
    assert response.json() == {"stored": 1, "skipped": 0, "failed": 0}
    assert [job_id for _, job_id in github_app_client.log_downloads] == [world.job_a.github_job_id]

    again = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_a.id}/logs")
    assert again.json() == {"stored": 0, "skipped": 1, "failed": 0}


def test_fetch_run_logs_counts_per_job_failures_without_aborting(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        UpstreamServiceError("GitHub failed")
    )
    _as(api_client, world, "alice")

    response = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/runs/{world.run_a.id}/logs")

    assert response.status_code == 200
    assert response.json() == {"stored": 0, "skipped": 0, "failed": 1}


def test_fetch_job_log_rejects_oversized_download(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    api_settings: Settings,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = b"x" * (
        api_settings.log_max_bytes + 10
    )
    _as(api_client, world, "alice")

    response = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log")

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "log_too_large"
    assert list(api_settings.log_storage_local_root.rglob("*.log")) == []


def test_fetch_job_log_rejects_incomplete_job(
    api_client: TestClient,
    world: World,
    db_factory: sessionmaker[Session],
    github_app_client: FakeGitHubAppClient,
) -> None:
    with db_factory() as db:
        job = db.get(WorkflowJob, world.job_a.id)
        assert job is not None
        job.status = "in_progress"
        db.commit()

    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = b"log\n"
    _as(api_client, world, "alice")
    response = api_client.post(f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"


def test_expired_log_read_returns_410(
    api_client: TestClient,
    world: World,
    db_factory: sessionmaker[Session],
    github_app_client: FakeGitHubAppClient,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = b"log\n"
    _as(api_client, world, "alice")
    url = f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"
    assert api_client.post(url).status_code == 200

    with db_factory() as db:
        log = db.scalar(select(WorkflowLog).where(WorkflowLog.workflow_job_id == world.job_a.id))
        assert log is not None
        log.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    response = api_client.get(url)
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "log_expired"


def test_log_response_is_bounded_and_marks_truncation(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    api_settings: Settings,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        b"a" * 200 + b"\n"
    )
    _as(api_client, world, "alice")
    url = f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"
    assert api_client.post(url).status_code == 200

    settings = api_settings.model_copy(update={"log_response_max_bytes": 50})
    api_app = api_client.app
    api_app.state.settings = settings
    # The app's settings dependency reads app.state.settings; restore after.
    try:
        response = api_client.get(url)
    finally:
        api_app.state.settings = api_settings

    assert response.status_code == 200
    body = response.json()
    assert body["content_truncated"] is True
    assert len(body["content"]) == 50


# --- log analysis endpoint ---------------------------------------------------


def test_log_analysis_endpoint_returns_structured_signals(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        b"2026-01-01T10:00:00Z ##[group]Run tests\n"
        b"2026-01-01T10:00:01Z FAILED tests/test_api.py::test_health\n"
        b"2026-01-01T10:00:02Z ##[error]Process completed with exit code 1.\n"
        b"2026-01-01T10:00:03Z ##[endgroup]\n"
    )
    _as(api_client, world, "viewer")
    base = f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"

    missing = api_client.get(f"{base}/analysis")
    assert missing.status_code == 404

    assert (
        api_client.post(
            f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"
        ).status_code
        == 403
    )

    _as(api_client, world, "alice")
    assert api_client.post(base).status_code == 200
    _as(api_client, world, "viewer")
    response = api_client.get(f"{base}/analysis")

    assert response.status_code == 200
    body = response.json()
    assert body["line_count"] == 4
    assert body["sections"] == ["Run tests"]
    assert body["error_count"] == 1
    assert body["exit_codes"] == [1]
    assert body["first_signal_line"] == 2
    assert body["truncated"] is False
    kinds = [signal["kind"] for signal in body["signals"]]
    assert kinds == ["test_failure", "error_marker", "exit_code"]
    assert body["signals"][0]["section"] == "Run tests"
    assert body["signals"][0]["timestamp"].startswith("2026-01-01T10:00:01")
    assert "storage_key" not in body


def test_log_analysis_requires_auth_and_tenant_scope(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        b"FAILED tests/test_x.py::test_y\n"
    )
    url = f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log/analysis"
    assert api_client.get(url).status_code == 401

    _as(api_client, world, "alice")
    assert (
        api_client.post(
            f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"
        ).status_code
        == 200
    )
    assert api_client.get(url).status_code == 200

    _as(api_client, world, "bob")
    assert api_client.get(url).status_code == 404
    assert (
        api_client.get(
            f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_b.id}/log/analysis"
        ).status_code
        == 404
    )


def test_log_analysis_returns_410_for_expired_log(
    api_client: TestClient,
    world: World,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        b"FAILED test\n"
    )
    _as(api_client, world, "alice")
    base = f"/api/v1/repositories/{world.repo_a.id}/jobs/{world.job_a.id}/log"
    assert api_client.post(base).status_code == 200

    with db_factory() as db:
        log = db.scalar(select(WorkflowLog).where(WorkflowLog.workflow_job_id == world.job_a.id))
        assert log is not None
        log.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    response = api_client.get(f"{base}/analysis")
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "log_expired"


# --- service-level tests ----------------------------------------------------


def test_line_limit_marks_stored_log_truncated(
    world: World,
    db_factory: sessionmaker[Session],
    github_app_client: FakeGitHubAppClient,
    api_settings: Settings,
    tmp_path: Path,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = (
        b"one\ntwo\nthree\nfour\nfive\n"
    )
    settings = api_settings.model_copy(update={"log_max_lines": 3})
    storage = LocalLogStorage(tmp_path / "logs")

    with db_factory() as db:
        job = db.get(WorkflowJob, world.job_a.id)
        repository = db.get(Repository, world.repo_a.id)
        assert job is not None and repository is not None
        log = fetch_job_log(
            db,
            client=github_app_client,
            settings=settings,
            storage=storage,
            repository=repository,
            job=job,
        )
        db.commit()
        db.refresh(log)
        assert log.is_truncated is True
        text, truncated = read_job_log(storage=storage, settings=settings, log=log)
        assert truncated is False
        assert "[TRUNCATED: line limit reached]" in text


def test_service_rejects_oversized_log_without_writing(
    world: World,
    db_factory: sessionmaker[Session],
    github_app_client: FakeGitHubAppClient,
    api_settings: Settings,
    tmp_path: Path,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = b"y" * 200
    settings = api_settings.model_copy(update={"log_max_bytes": 100})
    storage = LocalLogStorage(tmp_path / "logs")

    with db_factory() as db:
        job = db.get(WorkflowJob, world.job_a.id)
        repository = db.get(Repository, world.repo_a.id)
        assert job is not None and repository is not None
        with pytest.raises(LogTooLargeError):
            fetch_job_log(
                db,
                client=github_app_client,
                settings=settings,
                storage=storage,
                repository=repository,
                job=job,
            )
        assert db.scalar(select(WorkflowLog)) is None
    assert list((tmp_path / "logs").rglob("*.log")) == []


def test_service_read_expired_log_raises(
    world: World,
    db_factory: sessionmaker[Session],
    github_app_client: FakeGitHubAppClient,
    api_settings: Settings,
    tmp_path: Path,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = b"log\n"
    storage = LocalLogStorage(tmp_path / "logs")
    with db_factory() as db:
        job = db.get(WorkflowJob, world.job_a.id)
        repository = db.get(Repository, world.repo_a.id)
        assert job is not None and repository is not None
        log = fetch_job_log(
            db,
            client=github_app_client,
            settings=api_settings,
            storage=storage,
            repository=repository,
            job=job,
        )
        db.commit()
        with pytest.raises(LogExpiredError):
            read_job_log(
                storage=storage,
                settings=api_settings,
                log=log,
                now=datetime.now(UTC) + timedelta(days=api_settings.log_retention_days + 1),
            )


def test_purge_expired_logs_removes_artifact_and_row(
    world: World,
    db_factory: sessionmaker[Session],
    github_app_client: FakeGitHubAppClient,
    api_settings: Settings,
    tmp_path: Path,
) -> None:
    github_app_client.job_logs[(world.repo_a.full_name, world.job_a.github_job_id)] = b"log\n"
    storage = LocalLogStorage(tmp_path / "logs")
    with db_factory() as db:
        job = db.get(WorkflowJob, world.job_a.id)
        repository = db.get(Repository, world.repo_a.id)
        assert job is not None and repository is not None
        fetch_job_log(
            db,
            client=github_app_client,
            settings=api_settings,
            storage=storage,
            repository=repository,
            job=job,
        )
        db.commit()

    with db_factory() as db:
        deleted = purge_expired_logs(
            db,
            storage=storage,
            now=datetime.now(UTC) + timedelta(days=api_settings.log_retention_days + 1),
        )
        assert deleted == 1
        assert db.scalar(select(WorkflowLog)) is None
    assert list((tmp_path / "logs").rglob("*.log")) == []
