"""GitHub webhook verification, idempotency and event handling tests."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_task_dispatcher
from app.core.config import Settings
from app.core.dependencies import get_db
from app.core.metrics import METRICS
from app.main import create_app
from app.models import (
    GithubInstallation,
    InvestigationJob,
    InvestigationStatus,
    Repository,
    WebhookDelivery,
    WebhookStatus,
    WorkflowJob,
    WorkflowRun,
    WorkflowStep,
)
from app.security.webhooks import compute_signature
from tests.factories import (
    make_installation,
    make_organization,
    make_repository,
    make_user,
)
from tests.fakes import FakeTaskDispatcher

SECRET = "test-webhook-secret"


@dataclass
class WebhookWorld:
    installation_pk: uuid.UUID
    github_installation_id: int
    repo_pk: uuid.UUID
    github_repo_id: int
    other_installation_pk: uuid.UUID
    other_github_installation_id: int
    other_repo_pk: uuid.UUID
    other_github_repo_id: int


@pytest.fixture
def world(db_factory: sessionmaker[Session]) -> WebhookWorld:
    with db_factory() as db:
        owner = make_user(db, "owner")
        organization = make_organization(db, owner)
        installation = make_installation(db, organization)
        repository = make_repository(db, installation, owner="acme")

        other_owner = make_user(db, "other")
        other_org = make_organization(db, other_owner)
        other_installation = make_installation(db, other_org)
        other_repository = make_repository(db, other_installation, owner="other")
        db.commit()
        return WebhookWorld(
            installation_pk=installation.id,
            github_installation_id=installation.installation_id,
            repo_pk=repository.id,
            github_repo_id=repository.github_repository_id,
            other_installation_pk=other_installation.id,
            other_github_installation_id=other_installation.installation_id,
            other_repo_pk=other_repository.id,
            other_github_repo_id=other_repository.github_repository_id,
        )


def _headers(
    event: str,
    delivery_id: str,
    body: bytes,
    *,
    secret: str = SECRET,
    signature: str | None = None,
    content_type: str = "application/json",
) -> dict[str, str]:
    return {
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery_id,
        "X-Hub-Signature-256": signature
        if signature is not None
        else compute_signature(secret, body),
        "Content-Type": content_type,
    }


def _post(
    client: TestClient,
    event: str,
    delivery_id: str,
    payload: Any,
    **kwargs: Any,
):
    body = json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
    headers = _headers(event, delivery_id, body, **kwargs)
    return client.post("/api/v1/webhooks/github", content=body, headers=headers)


def _installation_payload(
    world: WebhookWorld,
    action: str,
    *,
    installation_id: int | None = None,
    login: str = "acme",
    account_type: str = "Organization",
    suspended_at: str | None = None,
) -> dict:
    return {
        "action": action,
        "installation": {
            "id": installation_id or world.github_installation_id,
            "account": {"login": login, "type": account_type},
            "suspended_at": suspended_at,
        },
    }


def _repo_data(github_id: int, name: str, *, owner: str = "acme", **extra: Any) -> dict:
    return {
        "id": github_id,
        "name": name,
        "full_name": f"{owner}/{name}",
        "private": True,
        "default_branch": "main",
        "language": "Python",
        "archived": False,
        "owner": {"login": owner},
        **extra,
    }


def _workflow_run_payload(
    world: WebhookWorld,
    *,
    action: str = "completed",
    run_id: int = 555,
    run_attempt: int = 1,
    status: str = "completed",
    conclusion: str | None = "failure",
    started: str = "2026-12-22T10:00:00Z",
    updated: str = "2026-12-22T10:05:30Z",
    repository_id: int | None = None,
    installation_id: int | None = None,
) -> dict:
    return {
        "action": action,
        "workflow_run": {
            "id": run_id,
            "run_attempt": run_attempt,
            "workflow_id": 77,
            "name": "CI",
            "head_branch": "main",
            "head_sha": "a" * 40,
            "event": "push",
            "status": status,
            "conclusion": conclusion,
            "run_started_at": started,
            "created_at": started,
            "updated_at": updated,
            "html_url": f"https://github.com/acme/api/actions/runs/{run_id}",
            "actor": {"login": "octocat"},
        },
        "repository": {
            "id": repository_id or world.github_repo_id,
            "full_name": "acme/api",
        },
        "installation": {
            "id": installation_id or world.github_installation_id,
        },
    }


def _workflow_job_payload(
    world: WebhookWorld,
    *,
    action: str = "completed",
    job_id: int = 900,
    run_id: int = 555,
    run_attempt: int = 1,
    status: str = "completed",
    conclusion: str | None = "failure",
    steps: list[dict] | None = None,
    repository_id: int | None = None,
    installation_id: int | None = None,
) -> dict:
    return {
        "action": action,
        "workflow_job": {
            "id": job_id,
            "run_id": run_id,
            "run_attempt": run_attempt,
            "name": "test",
            "status": status,
            "conclusion": conclusion,
            "started_at": "2026-12-22T10:00:30Z",
            "completed_at": "2026-12-22T10:04:00Z",
            "runner_name": "GitHub Actions 1",
            "runner_group_name": "Default",
            "labels": ["ubuntu-latest"],
            "steps": steps
            if steps is not None
            else [
                {
                    "number": 1,
                    "name": "Checkout",
                    "status": "completed",
                    "conclusion": "success",
                    "started_at": "2026-12-22T10:00:31Z",
                    "completed_at": "2026-12-22T10:00:35Z",
                },
                {
                    "number": 2,
                    "name": "Run tests",
                    "status": "completed",
                    "conclusion": "failure",
                    "started_at": "2026-12-22T10:00:36Z",
                    "completed_at": "2026-12-22T10:03:50Z",
                },
            ],
        },
        "repository": {
            "id": repository_id or world.github_repo_id,
            "full_name": "acme/api",
        },
        "installation": {
            "id": installation_id or world.github_installation_id,
        },
    }


# --- signature and request validation ---------------------------------------


def test_valid_ping_is_recorded(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(api_client, "ping", "delivery-1", {"zen": "Keep it logically awesome."})

    assert response.status_code == 202
    assert response.json() == {"status": "processed"}
    with db_factory() as db:
        delivery = db.scalar(select(WebhookDelivery))
        assert delivery is not None
        assert delivery.delivery_id == "delivery-1"
        assert delivery.event_type == "ping"
        assert delivery.status is WebhookStatus.PROCESSED
        assert delivery.attempts == 1
        assert delivery.processed_at is not None
        assert delivery.payload == {"zen": "Keep it logically awesome."}


def test_missing_signature_is_rejected(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    body = json.dumps({"zen": "hi"}).encode()
    response = api_client.post(
        "/api/v1/webhooks/github",
        content=body,
        headers={
            "X-GitHub-Event": "ping",
            "X-GitHub-Delivery": "delivery-1",
            "Content-Type": "application/json",
        },
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_signature"
    with db_factory() as db:
        assert db.scalar(select(WebhookDelivery)) is None


def test_wrong_secret_signature_is_rejected(api_client: TestClient, world: WebhookWorld) -> None:
    response = _post(api_client, "ping", "delivery-1", {"zen": "hi"}, secret="wrong-secret")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_signature"


def test_tampered_body_is_rejected(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    original = json.dumps({"zen": "hi"}).encode()
    signature = compute_signature(SECRET, original)
    tampered = json.dumps({"zen": "evil"}).encode()
    response = api_client.post(
        "/api/v1/webhooks/github",
        content=tampered,
        headers=_headers("ping", "delivery-1", original, signature=signature),
    )

    assert response.status_code == 401
    with db_factory() as db:
        assert db.scalar(select(WebhookDelivery)) is None


def test_malformed_signature_is_rejected(api_client: TestClient, world: WebhookWorld) -> None:
    response = _post(api_client, "ping", "delivery-1", {"zen": "hi"}, signature="sha256=deadbeef")
    assert response.status_code == 401


def test_unconfigured_webhook_secret_returns_503(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    world: WebhookWorld,
) -> None:
    settings = api_settings.model_copy(update={"github_webhook_secret": None})
    app = create_app(settings)

    def override_get_db():
        session = db_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        response = _post(client, "ping", "delivery-1", {"zen": "hi"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "webhook_not_configured"


def test_wrong_content_type_is_rejected(api_client: TestClient, world: WebhookWorld) -> None:
    response = _post(api_client, "ping", "delivery-1", {"zen": "hi"}, content_type="text/plain")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_invalid_json_is_rejected(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(api_client, "ping", "delivery-1", b"not json")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"
    with db_factory() as db:
        assert db.scalar(select(WebhookDelivery)) is None


def test_non_object_json_is_rejected(api_client: TestClient, world: WebhookWorld) -> None:
    response = _post(api_client, "ping", "delivery-1", [1, 2, 3])
    assert response.status_code == 400


def test_non_finite_json_numbers_are_rejected(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(api_client, "ping", "delivery-1", b'{"value": NaN}')

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"
    with db_factory() as db:
        assert db.scalar(select(WebhookDelivery)) is None


@pytest.mark.parametrize("delivery_id", ["", "bad id!", "a" * 65])
def test_invalid_delivery_id_is_rejected(
    api_client: TestClient, world: WebhookWorld, delivery_id: str
) -> None:
    response = _post(api_client, "ping", delivery_id, {"zen": "hi"})
    assert response.status_code == 400


@pytest.mark.parametrize("event", ["", "Bad-Event", "UPPER", "a" * 65])
def test_invalid_event_type_is_rejected(
    api_client: TestClient, world: WebhookWorld, event: str
) -> None:
    response = _post(api_client, event, "delivery-1", {"zen": "hi"})
    assert response.status_code == 400


def test_oversized_webhook_body_is_rejected(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    world: WebhookWorld,
) -> None:
    settings = api_settings.model_copy(
        update={"webhook_max_body_bytes": 1024, "max_request_body_bytes": 4096}
    )
    app = create_app(settings)

    def override_get_db():
        session = db_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    body = json.dumps({"padding": "a" * 2000}).encode()
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/webhooks/github",
            content=body,
            headers=_headers("ping", "delivery-1", body),
        )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_duplicate_delivery_is_idempotent(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    first = _post(api_client, "workflow_run", "delivery-dup", _workflow_run_payload(world))
    assert first.status_code == 202
    assert first.json() == {"status": "processed"}

    # Same delivery id with a different body must not be applied again.
    second = _post(
        api_client,
        "workflow_run",
        "delivery-dup",
        _workflow_run_payload(world, conclusion="success"),
    )
    assert second.status_code == 200
    assert second.json() == {"status": "duplicate"}

    with db_factory() as db:
        assert len(db.scalars(select(WebhookDelivery)).all()) == 1
        runs = db.scalars(select(WorkflowRun)).all()
        assert len(runs) == 1
        assert runs[0].conclusion == "failure"


def test_unknown_event_is_recorded_as_ignored(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(api_client, "push", "delivery-push", {"ref": "refs/heads/main"})

    assert response.status_code == 202
    assert response.json() == {"status": "ignored"}
    with db_factory() as db:
        delivery = db.scalar(select(WebhookDelivery))
        assert delivery is not None
        assert delivery.status is WebhookStatus.IGNORED
        assert delivery.processed_at is not None


def test_webhook_outcomes_are_counted_with_bounded_event_labels(
    api_client: TestClient, world: WebhookWorld
) -> None:
    METRICS.reset()
    try:
        ignored = _post(api_client, "push", "delivery-metric-ignored", {"ref": "main"})
        duplicate = _post(api_client, "push", "delivery-metric-ignored", {"ref": "main"})

        assert ignored.status_code == 202
        assert duplicate.status_code == 200
        metrics = METRICS.render()
        assert 'cifi_webhook_events_total{event="other",outcome="ignored"} 1' in metrics
        assert 'cifi_webhook_events_total{event="other",outcome="duplicate"} 1' in metrics
    finally:
        METRICS.reset()


def test_secret_and_signature_are_not_logged(
    api_client: TestClient, world: WebhookWorld, caplog: pytest.LogCaptureFixture
) -> None:
    body = json.dumps({"zen": "hi"}).encode()
    signature = compute_signature(SECRET, body)
    with caplog.at_level(logging.DEBUG):
        response = api_client.post(
            "/api/v1/webhooks/github",
            content=body,
            headers=_headers("ping", "delivery-log", body, signature=signature),
        )

    assert response.status_code == 202
    assert SECRET not in caplog.text
    assert signature not in caplog.text


# --- installation events -----------------------------------------------------


def test_installation_suspend_and_unsuspend(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    suspended = _post(
        api_client,
        "installation",
        "delivery-suspend",
        _installation_payload(world, "suspend", suspended_at="2026-12-22T10:00:00Z"),
    )
    assert suspended.status_code == 202
    assert suspended.json() == {"status": "processed"}
    with db_factory() as db:
        installation = db.get(GithubInstallation, world.installation_pk)
        assert installation is not None
        assert installation.suspended_at is not None

    unsuspended = _post(
        api_client,
        "installation",
        "delivery-unsuspend",
        _installation_payload(world, "unsuspend"),
    )
    assert unsuspended.status_code == 202
    with db_factory() as db:
        installation = db.get(GithubInstallation, world.installation_pk)
        assert installation is not None
        assert installation.suspended_at is None


def test_installation_created_updates_account_metadata(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(
        api_client,
        "installation",
        "delivery-created",
        _installation_payload(world, "created", login="acme-inc", account_type="User"),
    )

    assert response.status_code == 202
    with db_factory() as db:
        installation = db.get(GithubInstallation, world.installation_pk)
        assert installation is not None
        assert installation.account_login == "acme-inc"
        assert installation.account_type.value == "user"


def test_installation_deleted_removes_local_records(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(
        api_client,
        "installation",
        "delivery-deleted",
        _installation_payload(world, "deleted"),
    )

    assert response.status_code == 202
    with db_factory() as db:
        assert db.get(GithubInstallation, world.installation_pk) is None
        assert db.get(Repository, world.repo_pk) is None
        # Another tenant's installation is untouched.
        assert db.get(GithubInstallation, world.other_installation_pk) is not None


def test_installation_event_for_unknown_installation_is_ignored(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(
        api_client,
        "installation",
        "delivery-unknown",
        _installation_payload(world, "suspend", installation_id=999_999),
    )

    assert response.status_code == 202
    assert response.json() == {"status": "ignored"}
    with db_factory() as db:
        delivery = db.scalar(select(WebhookDelivery))
        assert delivery is not None
        assert delivery.status is WebhookStatus.IGNORED


def test_installation_repositories_added_and_updated(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    with db_factory() as db:
        existing = db.get(Repository, world.repo_pk)
        assert existing is not None
        existing.monitoring_enabled = True
        db.commit()

    payload = {
        "action": "added",
        "installation": {"id": world.github_installation_id},
        "repositories_added": [
            _repo_data(world.github_repo_id, "api", owner="acme-inc"),
            _repo_data(777_001, "worker"),
        ],
        "repositories_removed": [],
    }
    response = _post(api_client, "installation_repositories", "delivery-repos-add", payload)

    assert response.status_code == 202
    with db_factory() as db:
        repos = {
            repo.name: repo
            for repo in db.scalars(
                select(Repository).where(Repository.installation_id == world.installation_pk)
            ).all()
        }
        assert set(repos) == {"api", "worker"}
        assert repos["api"].full_name == "acme-inc/api"
        assert repos["api"].monitoring_enabled is True
        assert repos["worker"].monitoring_enabled is False
        assert repos["worker"].github_repository_id == 777_001
        # Another tenant's repository is untouched.
        assert db.get(Repository, world.other_repo_pk) is not None


def test_installation_repositories_removed_deletes_repository(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    payload = {
        "action": "removed",
        "installation": {"id": world.github_installation_id},
        "repositories_added": [],
        "repositories_removed": [
            {"id": world.github_repo_id, "name": "api", "full_name": "acme/api"}
        ],
    }
    response = _post(api_client, "installation_repositories", "delivery-repos-rm", payload)

    assert response.status_code == 202
    with db_factory() as db:
        assert db.get(Repository, world.repo_pk) is None
        assert db.get(Repository, world.other_repo_pk) is not None


def test_installation_repositories_unknown_installation_is_ignored(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    payload = {
        "action": "added",
        "installation": {"id": 999_999},
        "repositories_added": [_repo_data(888_001, "mystery")],
        "repositories_removed": [],
    }
    response = _post(api_client, "installation_repositories", "delivery-unknown", payload)

    assert response.status_code == 202
    assert response.json() == {"status": "ignored"}
    with db_factory() as db:
        names = {repo.name for repo in db.scalars(select(Repository)).all()}
        assert "mystery" not in names


# --- workflow_run events -----------------------------------------------------


def test_workflow_run_completed_is_ingested(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(api_client, "workflow_run", "delivery-run-1", _workflow_run_payload(world))

    assert response.status_code == 202
    assert response.json() == {"status": "processed"}
    with db_factory() as db:
        run = db.scalar(select(WorkflowRun))
        assert run is not None
        assert run.repository_id == world.repo_pk
        assert run.github_run_id == 555
        assert run.run_attempt == 1
        assert run.workflow_id == 77
        assert run.workflow_name == "CI"
        assert run.head_branch == "main"
        assert run.head_sha == "a" * 40
        assert run.event == "push"
        assert run.status == "completed"
        assert run.conclusion == "failure"
        assert run.actor_login == "octocat"
        assert run.html_url == "https://github.com/acme/api/actions/runs/555"
        assert run.run_started_at is not None
        assert run.completed_at is not None
        assert run.duration_seconds == 330


def test_workflow_run_updates_same_attempt(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    in_progress = _workflow_run_payload(
        world,
        action="in_progress",
        status="in_progress",
        conclusion=None,
        updated="2026-12-22T10:01:00Z",
    )
    assert _post(api_client, "workflow_run", "delivery-1", in_progress).status_code == 202
    completed = _workflow_run_payload(world)
    assert _post(api_client, "workflow_run", "delivery-2", completed).status_code == 202

    with db_factory() as db:
        runs = db.scalars(select(WorkflowRun)).all()
        assert len(runs) == 1
        assert runs[0].status == "completed"
        assert runs[0].conclusion == "failure"
        assert runs[0].completed_at is not None
        assert runs[0].duration_seconds == 330


def test_workflow_run_attempts_are_separate_rows(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    assert (
        _post(
            api_client,
            "workflow_run",
            "delivery-attempt-1",
            _workflow_run_payload(world, run_attempt=1, conclusion="failure"),
        ).status_code
        == 202
    )
    assert (
        _post(
            api_client,
            "workflow_run",
            "delivery-attempt-2",
            _workflow_run_payload(world, run_attempt=2, conclusion="success"),
        ).status_code
        == 202
    )

    with db_factory() as db:
        runs = db.scalars(select(WorkflowRun).order_by(WorkflowRun.run_attempt)).all()
        assert [(r.run_attempt, r.conclusion) for r in runs] == [
            (1, "failure"),
            (2, "success"),
        ]


def test_workflow_run_unknown_repository_is_ignored(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    payload = _workflow_run_payload(world, repository_id=999_999)
    response = _post(api_client, "workflow_run", "delivery-unknown", payload)

    assert response.status_code == 202
    assert response.json() == {"status": "ignored"}
    with db_factory() as db:
        assert db.scalars(select(WorkflowRun)).all() == []


def test_workflow_run_mismatched_installation_is_ignored(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    # Repository belongs to the other tenant's installation, but the payload
    # claims our installation id. Must not cross tenants.
    payload = _workflow_run_payload(
        world,
        repository_id=world.other_github_repo_id,
        installation_id=world.github_installation_id,
    )
    response = _post(api_client, "workflow_run", "delivery-mismatch", payload)

    assert response.status_code == 202
    assert response.json() == {"status": "ignored"}
    with db_factory() as db:
        assert db.scalars(select(WorkflowRun)).all() == []


def test_malformed_workflow_run_payload_is_recorded_as_failed(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(api_client, "workflow_run", "delivery-malformed", {"action": "completed"})

    assert response.status_code == 202
    assert response.json() == {"status": "failed"}
    with db_factory() as db:
        delivery = db.scalar(select(WebhookDelivery))
        assert delivery is not None
        assert delivery.status is WebhookStatus.FAILED
        assert delivery.error_message is not None
        assert "workflow_run" in delivery.error_message
        assert db.scalars(select(WorkflowRun)).all() == []


# --- workflow_job events -----------------------------------------------------


def test_workflow_job_and_steps_are_ingested(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    assert (
        _post(api_client, "workflow_run", "delivery-run", _workflow_run_payload(world)).status_code
        == 202
    )
    response = _post(api_client, "workflow_job", "delivery-job-1", _workflow_job_payload(world))

    assert response.status_code == 202
    assert response.json() == {"status": "processed"}
    with db_factory() as db:
        run = db.scalar(select(WorkflowRun))
        assert run is not None
        job = db.scalar(select(WorkflowJob))
        assert job is not None
        assert job.workflow_run_id == run.id
        assert job.github_job_id == 900
        assert job.name == "test"
        assert job.status == "completed"
        assert job.conclusion == "failure"
        assert job.runner_name == "GitHub Actions 1"
        assert job.runner_group_name == "Default"
        assert job.labels == ["ubuntu-latest"]
        steps = db.scalars(select(WorkflowStep).order_by(WorkflowStep.number)).all()
        assert [(s.number, s.name, s.conclusion) for s in steps] == [
            (1, "Checkout", "success"),
            (2, "Run tests", "failure"),
        ]


def test_workflow_job_updates_existing_job_and_steps(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    _post(api_client, "workflow_run", "delivery-run", _workflow_run_payload(world))
    in_progress = _workflow_job_payload(
        world,
        action="in_progress",
        status="in_progress",
        conclusion=None,
        steps=[{"number": 1, "name": "Checkout", "status": "completed", "conclusion": "success"}],
    )
    assert _post(api_client, "workflow_job", "delivery-job-1", in_progress).status_code == 202
    completed = _workflow_job_payload(world)
    assert _post(api_client, "workflow_job", "delivery-job-2", completed).status_code == 202

    with db_factory() as db:
        jobs = db.scalars(select(WorkflowJob)).all()
        assert len(jobs) == 1
        assert jobs[0].status == "completed"
        assert jobs[0].conclusion == "failure"
        steps = db.scalars(select(WorkflowStep).order_by(WorkflowStep.number)).all()
        assert len(steps) == 2
        assert steps[1].conclusion == "failure"


def test_workflow_job_creates_placeholder_run(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    # No workflow_run event delivered first.
    response = _post(
        api_client,
        "workflow_job",
        "delivery-job-first",
        _workflow_job_payload(world, run_id=777, run_attempt=2),
    )

    assert response.status_code == 202
    with db_factory() as db:
        run = db.scalar(select(WorkflowRun))
        assert run is not None
        assert run.github_run_id == 777
        assert run.run_attempt == 2
        job = db.scalar(select(WorkflowJob))
        assert job is not None
        assert job.workflow_run_id == run.id


def test_workflow_job_unknown_repository_is_ignored(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    response = _post(
        api_client,
        "workflow_job",
        "delivery-job-unknown",
        _workflow_job_payload(world, repository_id=999_999),
    )

    assert response.status_code == 202
    assert response.json() == {"status": "ignored"}
    with db_factory() as db:
        assert db.scalars(select(WorkflowRun)).all() == []
        assert db.scalars(select(WorkflowJob)).all() == []


def test_malformed_workflow_job_payload_is_recorded_as_failed(
    api_client: TestClient, world: WebhookWorld, db_factory: sessionmaker[Session]
) -> None:
    payload = _workflow_job_payload(world)
    del payload["workflow_job"]["id"]
    response = _post(api_client, "workflow_job", "delivery-job-malformed", payload)

    assert response.status_code == 202
    assert response.json() == {"status": "failed"}
    with db_factory() as db:
        delivery = db.scalar(select(WebhookDelivery))
        assert delivery is not None
        assert delivery.status is WebhookStatus.FAILED


def _celery_app(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    dispatcher: FakeTaskDispatcher,
):
    settings = api_settings.model_copy(
        update={
            "orchestration_backend": "celery",
            "redis_url": SecretStr("redis://localhost:6379/0"),
            "celery_task_always_eager": False,
        }
    )
    app = create_app(settings)

    def override_get_db():
        session = db_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_task_dispatcher] = lambda: dispatcher
    return app


def test_failed_run_webhook_enqueues_investigation_once_for_monitored_repo(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    world: WebhookWorld,
) -> None:
    with db_factory() as db:
        repository = db.get(Repository, world.repo_pk)
        assert repository is not None
        repository.monitoring_enabled = True
        db.commit()

    dispatcher = FakeTaskDispatcher()
    with TestClient(_celery_app(api_settings, db_factory, dispatcher)) as client:
        first = _post(
            client,
            "workflow_run",
            "auto-run-1",
            _workflow_run_payload(world, run_id=555, conclusion="failure"),
        )
        assert first.status_code == 202
        assert first.json() == {"status": "processed"}

        with db_factory() as db:
            run = db.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.repository_id == world.repo_pk,
                    WorkflowRun.github_run_id == 555,
                )
            )
            assert run is not None
            job = db.scalar(
                select(InvestigationJob).where(InvestigationJob.workflow_run_id == run.id)
            )
            assert job is not None
            assert job.status is InvestigationStatus.QUEUED
            assert job.attempt == 0
            assert job.failure_count == 0
            assert job.error_code is None
            assert len(dispatcher.tasks) == 1
            assert dispatcher.tasks[0].run_id == run.id
            assert dispatcher.tasks[0].force is False
            assert job.task_id == dispatcher.tasks[0].task_id

        # A broker redelivery of the same event with a new delivery id must not
        # create a second job or publish a second task.
        duplicate = _post(
            client,
            "workflow_run",
            "auto-run-2",
            _workflow_run_payload(world, run_id=555, conclusion="failure"),
        )
        assert duplicate.status_code == 202
        assert duplicate.json() == {"status": "processed"}
        assert len(dispatcher.tasks) == 1
        with db_factory() as db:
            assert db.scalar(select(func.count()).select_from(InvestigationJob)) == 1


def test_webhook_auto_enqueue_respects_monitoring_suspension_and_conclusion(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    world: WebhookWorld,
) -> None:
    dispatcher = FakeTaskDispatcher()
    with TestClient(_celery_app(api_settings, db_factory, dispatcher)) as client:
        # Monitoring disabled by default.
        assert (
            _post(
                client,
                "workflow_run",
                "skip-1",
                _workflow_run_payload(world, run_id=701, conclusion="failure"),
            ).status_code
            == 202
        )
        assert dispatcher.tasks == []

        with db_factory() as db:
            repository = db.get(Repository, world.repo_pk)
            installation = db.get(GithubInstallation, world.installation_pk)
            assert repository is not None and installation is not None
            repository.monitoring_enabled = True
            installation.suspended_at = datetime.now(UTC)
            db.commit()

        assert (
            _post(
                client,
                "workflow_run",
                "skip-2",
                _workflow_run_payload(world, run_id=702, conclusion="failure"),
            ).status_code
            == 202
        )
        assert dispatcher.tasks == []

        with db_factory() as db:
            installation = db.get(GithubInstallation, world.installation_pk)
            assert installation is not None
            installation.suspended_at = None
            db.commit()

        assert (
            _post(
                client,
                "workflow_run",
                "skip-3",
                _workflow_run_payload(world, run_id=703, conclusion="success"),
            ).status_code
            == 202
        )
        assert (
            _post(
                client,
                "workflow_run",
                "skip-4",
                _workflow_run_payload(world, run_id=704, status="in_progress", conclusion=None),
            ).status_code
            == 202
        )
        assert dispatcher.tasks == []
        with db_factory() as db:
            assert db.scalar(select(func.count()).select_from(InvestigationJob)) == 0

        accepted = _post(
            client,
            "workflow_run",
            "skip-5",
            _workflow_run_payload(world, run_id=705, conclusion="timed_out"),
        )
        assert accepted.status_code == 202
        assert accepted.json() == {"status": "processed"}
        assert len(dispatcher.tasks) == 1
        with db_factory() as db:
            run = db.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.repository_id == world.repo_pk,
                    WorkflowRun.github_run_id == 705,
                )
            )
            assert run is not None
            job = db.scalar(
                select(InvestigationJob).where(InvestigationJob.workflow_run_id == run.id)
            )
            assert job is not None
            assert job.status is InvestigationStatus.QUEUED
            assert job.task_id == dispatcher.tasks[0].task_id


def test_webhook_broker_failure_keeps_delivery_processed_and_job_queued(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    world: WebhookWorld,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with db_factory() as db:
        repository = db.get(Repository, world.repo_pk)
        assert repository is not None
        repository.monitoring_enabled = True
        db.commit()

    dispatcher = FakeTaskDispatcher(failures=1)
    with (
        caplog.at_level(logging.DEBUG),
        TestClient(_celery_app(api_settings, db_factory, dispatcher)) as client,
    ):
        response = _post(
            client,
            "workflow_run",
            "auto-broker-fail",
            _workflow_run_payload(world, run_id=706, conclusion="startup_failure"),
        )

    assert response.status_code == 202
    assert response.json() == {"status": "processed"}
    assert "secret-broker-detail" not in response.text
    assert "secret-broker-detail" not in caplog.text
    assert dispatcher.tasks == []
    with db_factory() as db:
        run = db.scalar(
            select(WorkflowRun).where(
                WorkflowRun.repository_id == world.repo_pk,
                WorkflowRun.github_run_id == 706,
            )
        )
        assert run is not None
        job = db.scalar(select(InvestigationJob).where(InvestigationJob.workflow_run_id == run.id))
        assert job is not None
        assert job.status is InvestigationStatus.QUEUED
        assert job.task_id is None
        assert job.error_code == "queue_unavailable"
        delivery = db.scalar(
            select(WebhookDelivery).where(WebhookDelivery.delivery_id == "auto-broker-fail")
        )
        assert delivery is not None
        assert delivery.status is WebhookStatus.PROCESSED
