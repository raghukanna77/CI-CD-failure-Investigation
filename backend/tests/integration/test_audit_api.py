"""Integration tests for audit event writes and the tenant-scoped read API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    AccountType,
    AuditLog,
    GithubInstallation,
    Organization,
    OrganizationMember,
    OrganizationRole,
    Repository,
    User,
    UserSession,
)
from app.security.tokens import generate_token, hash_token

SESSION_COOKIE = "cifi_session"
STATE_COOKIE = "cifi_oauth_state"


class World:
    def __init__(self, db_factory: sessionmaker[Session]) -> None:
        self.db_factory = db_factory
        with db_factory() as db:
            self.alice = self._user(db, "alice")
            self.bob = self._user(db, "bob")
            self.carol = self._user(db, "carol")
            self.dave = self._user(db, "dave")
            self.erin = self._user(db, "erin")

            self.org_a = self._org(db, "Org A", "org-a", self.alice, 1001)
            self.org_b = self._org(db, "Org B", "org-b", self.bob, 1002)
            self._member(db, self.org_a, self.carol, OrganizationRole.VIEWER)
            self._member(db, self.org_a, self.dave, OrganizationRole.DEVELOPER)
            self._member(db, self.org_a, self.erin, OrganizationRole.ADMIN)

            self.repo_a = self._repo(db, self.org_a, "acme", "repo-a", 2001)
            self.repo_b = self._repo(db, self.org_b, "other", "repo-b", 2002)

            self.tokens = {
                user.login: self._session(db, user)
                for user in (self.alice, self.bob, self.carol, self.dave, self.erin)
            }
            db.commit()

    @staticmethod
    def _user(db: Session, login: str) -> User:
        user = User(
            github_user_id=abs(hash(login)) % 10_000_000,
            login=login,
            name=login,
        )
        db.add(user)
        db.flush()
        return user

    @staticmethod
    def _org(
        db: Session, name: str, slug: str, owner: User, github_account_id: int
    ) -> Organization:
        org = Organization(
            name=name,
            slug=slug,
            github_account_id=github_account_id,
            created_by_user_id=owner.id,
        )
        db.add(org)
        db.flush()
        db.add(
            OrganizationMember(
                organization_id=org.id, user_id=owner.id, role=OrganizationRole.OWNER
            )
        )
        db.flush()
        return org

    @staticmethod
    def _member(db: Session, org: Organization, user: User, role: OrganizationRole) -> None:
        db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=role))
        db.flush()

    @staticmethod
    def _repo(
        db: Session, org: Organization, owner: str, name: str, github_repository_id: int
    ) -> Repository:
        installation = GithubInstallation(
            organization_id=org.id,
            installation_id=github_repository_id + 1000,
            account_login=owner,
            account_type=AccountType.ORGANIZATION,
        )
        db.add(installation)
        db.flush()
        repo = Repository(
            installation_id=installation.id,
            github_repository_id=github_repository_id,
            owner_login=owner,
            name=name,
            full_name=f"{owner}/{name}",
            default_branch="main",
        )
        db.add(repo)
        db.flush()
        return repo

    @staticmethod
    def _session(db: Session, user: User) -> str:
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
def world(db_factory: sessionmaker[Session]) -> World:
    return World(db_factory)


def _as(client: TestClient, world: World, login: str) -> TestClient:
    client.cookies.set(SESSION_COOKIE, world.tokens[login], path="/")
    csrf = client.get("/api/v1/auth/csrf")
    assert csrf.status_code == 204
    client.headers["X-CSRF-Token"] = csrf.headers["x-csrf-token"]
    return client


def test_role_update_writes_audit_event_and_admin_can_read_it(
    api_client: TestClient, world: World, db_factory: sessionmaker[Session]
) -> None:
    _as(api_client, world, "erin")  # admin
    response = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.dave.id}",
        json={"role": "viewer"},
        headers={"User-Agent": "AuditTest/1.0"},
    )
    assert response.status_code == 200

    listed = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs")
    assert listed.status_code == 200
    events = listed.json()
    assert len(events) == 1
    event = events[0]
    assert event["action"] == "organization.member_role_updated"
    assert event["resource_type"] == "organization_member"
    assert event["actor_user_id"] == str(world.erin.id)
    assert event["actor_login"] == "erin"
    assert event["user_agent"] == "AuditTest/1.0"
    assert event["ip_address"] == "testclient"
    assert event["context"] == {
        "target_user_id": str(world.dave.id),
        "previous_role": "developer",
        "new_role": "viewer",
    }
    assert "token" not in listed.text.lower()

    with db_factory() as db:
        row = db.scalar(select(AuditLog))
        assert row is not None
        assert row.organization_id == world.org_a.id
        assert row.actor_user_id == world.erin.id
        membership = db.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == world.org_a.id,
                OrganizationMember.user_id == world.dave.id,
            )
        )
        assert membership is not None
        assert row.resource_id == str(membership.id)


def test_member_removal_writes_audit_event(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "erin")
    response = api_client.delete(f"/api/v1/organizations/{world.org_a.id}/members/{world.dave.id}")
    assert response.status_code == 204

    listed = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs")
    assert listed.status_code == 200
    event = listed.json()[0]
    assert event["action"] == "organization.member_removed"
    assert event["context"] == {
        "target_user_id": str(world.dave.id),
        "role": "developer",
    }


def test_noop_role_update_does_not_write_audit_event(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.dave.id}",
        json={"role": "developer"},
    )
    assert response.status_code == 200
    listed = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs")
    assert listed.status_code == 200
    assert listed.json() == []


def test_repository_monitoring_update_writes_audit_event(
    api_client: TestClient, world: World
) -> None:
    _as(api_client, world, "dave")
    response = api_client.patch(
        f"/api/v1/repositories/{world.repo_a.id}",
        json={"monitoring_enabled": True},
    )
    assert response.status_code == 200

    _as(api_client, world, "alice")  # audit endpoint requires admin/owner
    listed = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs")
    assert listed.status_code == 200
    events = listed.json()
    assert len(events) == 1
    assert events[0]["action"] == "repository.monitoring_updated"
    assert events[0]["resource_type"] == "repository"
    assert events[0]["resource_id"] == str(world.repo_a.id)
    assert events[0]["actor_login"] == "dave"
    assert events[0]["context"] == {"monitoring_enabled": True}


@pytest.mark.parametrize("login", ["carol", "dave"])
def test_viewer_and_developer_cannot_read_audit_logs(
    api_client: TestClient, world: World, login: str
) -> None:
    _as(api_client, world, login)
    response = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_audit_logs_are_tenant_scoped_and_require_membership(
    api_client: TestClient, world: World
) -> None:
    _as(api_client, world, "alice")
    cross_org = api_client.get(f"/api/v1/organizations/{world.org_b.id}/audit-logs")
    assert cross_org.status_code == 404

    _as(api_client, world, "bob")
    own_org = api_client.get(f"/api/v1/organizations/{world.org_b.id}/audit-logs")
    assert own_org.status_code == 200
    assert own_org.json() == []


def test_audit_logs_require_authentication(api_client: TestClient, world: World) -> None:
    response = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs")
    assert response.status_code == 401


def test_audit_logs_are_newest_first_and_honour_limit(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    for enabled in (True, False, True):
        assert (
            api_client.patch(
                f"/api/v1/repositories/{world.repo_a.id}",
                json={"monitoring_enabled": enabled},
            ).status_code
            == 200
        )

    all_events = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs")
    assert all_events.status_code == 200
    events = all_events.json()
    assert [event["context"]["monitoring_enabled"] for event in events] == [True, False, True]

    limited = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs?limit=1")
    assert limited.status_code == 200
    assert [event["context"]["monitoring_enabled"] for event in limited.json()] == [True]


@pytest.mark.parametrize("limit", ["0", "101", "not-a-number"])
def test_audit_logs_limit_validation(api_client: TestClient, world: World, limit: str) -> None:
    _as(api_client, world, "alice")
    response = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs?limit={limit}")
    assert response.status_code == 422


def test_login_records_user_audit_event_without_secrets(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    login = api_client.get("/api/v1/auth/github/login", follow_redirects=False)
    assert login.status_code == 302
    state = api_client.cookies.get(STATE_COOKIE) or ""
    callback = api_client.get(
        f"/api/v1/auth/github/callback?code=valid-code&state={state}",
        follow_redirects=False,
        headers={"User-Agent": "AuditLogin/1.0"},
    )
    assert callback.status_code == 302

    with db_factory() as db:
        rows = list(db.scalars(select(AuditLog)).all())
        assert len(rows) == 1
        row = rows[0]
        assert row.action == "auth.login"
        assert row.organization_id is None
        assert row.actor_user_id is not None
        assert row.resource_type == "user"
        assert row.resource_id == str(row.actor_user_id)
        assert row.user_agent == "AuditLogin/1.0"
        assert row.ip_address == "testclient"
        assert row.context == {"provider": "github"}
        raw_cookie = api_client.cookies.get(SESSION_COOKIE)
        assert raw_cookie
        serialised = f"{row.context}{row.user_agent}{row.resource_id}"
        assert raw_cookie not in serialised
        assert state not in serialised


def test_logout_records_actor_audit_event(
    api_client: TestClient, world: World, db_factory: sessionmaker[Session]
) -> None:
    _as(api_client, world, "carol")
    response = api_client.post("/api/v1/auth/logout")
    assert response.status_code == 204

    with db_factory() as db:
        row = db.scalar(select(AuditLog).where(AuditLog.action == "auth.logout"))
        assert row is not None
        assert row.actor_user_id == world.carol.id
        assert row.organization_id is None
        assert row.resource_type == "user"


def test_audit_log_row_has_uuid_and_timestamp(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "dave")
    assert (
        api_client.patch(
            f"/api/v1/repositories/{world.repo_a.id}", json={"monitoring_enabled": True}
        ).status_code
        == 200
    )
    _as(api_client, world, "alice")
    listed = api_client.get(f"/api/v1/organizations/{world.org_a.id}/audit-logs")
    assert listed.status_code == 200
    event = listed.json()[0]
    uuid.UUID(event["id"])
    created_at = datetime.fromisoformat(event["created_at"].replace("Z", "+00:00"))
    assert created_at.tzinfo is not None
