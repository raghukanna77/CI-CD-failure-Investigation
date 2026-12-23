"""Integration tests for queued investigation API endpoints and webhook dispatch."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_task_dispatcher
from app.core.config import Settings
from app.core.dependencies import get_db
from app.main import create_app
from app.models import (
    InvestigationJob,
    InvestigationStatus,
    OrganizationMember,
    OrganizationRole,
    UserSession,
)
from app.security.tokens import generate_token, hash_token
from tests.factories import (
    make_installation,
    make_organization,
    make_repository,
    make_user,
    make_workflow_run,
)
from tests.fakes import FakeTaskDispatcher

SESSION_COOKIE = "cifi_session"


@dataclass
class ApiWorld:
    tokens: dict[str, str]
    repo_a_id: uuid.UUID
    run_a_id: uuid.UUID
    repo_b_id: uuid.UUID
    run_b_id: uuid.UUID


@pytest.fixture
def world(db_factory: sessionmaker[Session]) -> ApiWorld:
    with db_factory() as db:
        alice = make_user(db, "alice")
        viewer = make_user(db, "viewer")
        bob = make_user(db, "bob")
        org_a = make_organization(db, alice)
        db.add(
            OrganizationMember(
                organization_id=org_a.id,
                user_id=viewer.id,
                role=OrganizationRole.VIEWER,
            )
        )
        db.flush()
        org_b = make_organization(db, bob)

        installation_a = make_installation(db, org_a)
        repo_a = make_repository(db, installation_a, owner="acme")
        run_a = make_workflow_run(db, repo_a, github_run_id=9201)
        installation_b = make_installation(db, org_b)
        repo_b = make_repository(db, installation_b, owner="other")
        run_b = make_workflow_run(db, repo_b, github_run_id=9202)

        tokens = {user.login: _session(db, user) for user in (alice, viewer, bob)}
        db.commit()
        return ApiWorld(
            tokens=tokens,
            repo_a_id=repo_a.id,
            run_a_id=run_a.id,
            repo_b_id=repo_b.id,
            run_b_id=run_b.id,
        )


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


def _as(client: TestClient, world: ApiWorld, login: str) -> None:
    client.cookies.set(SESSION_COOKIE, world.tokens[login], path="/")
    csrf = client.get("/api/v1/auth/csrf")
    assert csrf.status_code == 204
    client.headers["X-CSRF-Token"] = csrf.headers["x-csrf-token"]


def _url(world: ApiWorld, suffix: str = "") -> str:
    return f"/api/v1/repositories/{world.repo_a_id}/runs/{world.run_a_id}/investigation{suffix}"


def _celery_settings(api_settings: Settings) -> Settings:
    return api_settings.model_copy(
        update={
            "orchestration_backend": "celery",
            "redis_url": SecretStr("redis://localhost:6379/0"),
            "celery_task_always_eager": False,
        }
    )


def _celery_app(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    dispatcher: FakeTaskDispatcher,
) -> FastAPI:
    app = create_app(_celery_settings(api_settings))

    def override_get_db():
        session = db_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_task_dispatcher] = lambda: dispatcher
    return app


def test_queue_endpoint_publishes_durable_job_and_status_is_readable(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    world: ApiWorld,
) -> None:
    dispatcher = FakeTaskDispatcher()
    app = _celery_app(api_settings, db_factory, dispatcher)
    with TestClient(app) as client:
        _as(client, world, "alice")
        response = client.post(_url(world, "/queue"))
        assert response.status_code == 202
        body = response.json()
        assert body["workflow_run_id"] == str(world.run_a_id)
        assert body["status"] == InvestigationStatus.QUEUED.value
        assert body["attempt"] == 0
        assert body["max_attempts"] == api_settings.investigation_max_attempts
        assert body["failure_count"] == 0
        assert body["queued_at"] is not None
        assert body["started_at"] is None
        assert body["completed_at"] is None
        assert body["error_code"] is None
        assert body["error_message"] is None
        assert "task_id" not in body

        assert len(dispatcher.tasks) == 1
        task = dispatcher.tasks[0]
        assert task.run_id == world.run_a_id
        assert task.force is False
        assert task.task_id

        with db_factory() as db:
            job = db.scalar(
                select(InvestigationJob).where(InvestigationJob.workflow_run_id == world.run_a_id)
            )
            assert job is not None
            assert job.id == uuid.UUID(body["id"])
            assert job.status is InvestigationStatus.QUEUED
            assert job.task_id == task.task_id

        duplicate = client.post(_url(world, "/queue"))
        assert duplicate.status_code == 202
        assert duplicate.json()["id"] == body["id"]
        assert len(dispatcher.tasks) == 1
        with db_factory() as db:
            assert db.scalar(select(func.count()).select_from(InvestigationJob)) == 1

        _as(client, world, "viewer")
        status_response = client.get(_url(world, "/status"))
        assert status_response.status_code == 200
        assert status_response.json()["id"] == body["id"]
        assert status_response.json()["status"] == InvestigationStatus.QUEUED.value


def test_queue_endpoint_records_broker_failure_and_retries_on_next_request(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    world: ApiWorld,
) -> None:
    dispatcher = FakeTaskDispatcher(failures=1)
    app = _celery_app(api_settings, db_factory, dispatcher)
    with TestClient(app) as client:
        _as(client, world, "alice")
        failed_publish = client.post(_url(world, "/queue"))
        assert failed_publish.status_code == 202
        body = failed_publish.json()
        assert body["status"] == InvestigationStatus.QUEUED.value
        assert body["error_code"] == "queue_unavailable"
        assert "secret-broker-detail" not in failed_publish.text
        assert dispatcher.tasks == []
        with db_factory() as db:
            job = db.scalar(
                select(InvestigationJob).where(InvestigationJob.workflow_run_id == world.run_a_id)
            )
            assert job is not None
            assert job.task_id is None
            assert job.error_code == "queue_unavailable"

        retried = client.post(_url(world, "/queue"))
        assert retried.status_code == 202
        retry_body = retried.json()
        assert retry_body["error_code"] is None
        assert retry_body["error_message"] is None
        assert retry_body["id"] == body["id"]
        assert len(dispatcher.tasks) == 1
        with db_factory() as db:
            job = db.scalar(
                select(InvestigationJob).where(InvestigationJob.workflow_run_id == world.run_a_id)
            )
            assert job is not None
            assert job.task_id == dispatcher.tasks[0].task_id


def test_queue_and_status_enforce_auth_rbac_and_tenant_scope(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    world: ApiWorld,
) -> None:
    dispatcher = FakeTaskDispatcher()
    app = _celery_app(api_settings, db_factory, dispatcher)
    with TestClient(app) as client:
        assert client.post(_url(world, "/queue")).status_code == 401
        assert client.get(_url(world, "/status")).status_code == 401

        _as(client, world, "alice")
        assert client.post(_url(world, "/queue")).status_code == 202
        assert len(dispatcher.tasks) == 1

        _as(client, world, "viewer")
        forbidden = client.post(_url(world, "/queue"))
        assert forbidden.status_code == 403
        assert forbidden.json()["error"]["code"] == "forbidden"
        assert client.get(_url(world, "/status")).status_code == 200

        _as(client, world, "bob")
        assert client.post(_url(world, "/queue")).status_code == 404
        assert client.get(_url(world, "/status")).status_code == 404

        _as(client, world, "alice")
        assert (
            client.post(
                f"/api/v1/repositories/{world.repo_a_id}/runs/{world.run_b_id}/investigation/queue"
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/repositories/{world.repo_a_id}/runs/{world.run_b_id}/investigation/status"
            ).status_code
            == 404
        )
        missing = client.get(
            f"/api/v1/repositories/{world.repo_a_id}/runs/{uuid.uuid4()}/investigation/status"
        )
        assert missing.status_code == 404
        assert len(dispatcher.tasks) == 1


def test_queue_returns_503_when_orchestration_is_inline(
    api_client: TestClient, world: ApiWorld
) -> None:
    _as(api_client, world, "alice")
    response = api_client.post(_url(world, "/queue"))
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "orchestration_not_configured"
    assert api_client.get(_url(world, "/status")).status_code == 404


def test_queue_conflicts_when_forced_while_running(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    world: ApiWorld,
) -> None:
    dispatcher = FakeTaskDispatcher()
    app = _celery_app(api_settings, db_factory, dispatcher)
    with db_factory() as db:
        db.add(
            InvestigationJob(
                workflow_run_id=world.run_a_id,
                status=InvestigationStatus.RUNNING,
                attempt=1,
                max_attempts=3,
                failure_count=0,
                started_at=datetime.now(UTC),
                task_id="running-task",
            )
        )
        db.commit()

    with TestClient(app) as client:
        _as(client, world, "alice")
        idempotent = client.post(_url(world, "/queue"))
        assert idempotent.status_code == 202
        assert idempotent.json()["status"] == InvestigationStatus.RUNNING.value
        assert dispatcher.tasks == []

        conflict = client.post(_url(world, "/queue"), params={"force": "true"})
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "conflict"
        assert dispatcher.tasks == []
