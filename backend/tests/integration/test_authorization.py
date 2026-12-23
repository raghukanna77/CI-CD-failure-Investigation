"""Authorization, RBAC, cross-tenant (IDOR) and mass-assignment tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    AccountType,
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


class World:
    def __init__(self, db_factory: sessionmaker[Session]) -> None:
        self.db_factory = db_factory
        with db_factory() as db:
            self.alice = self._user(db, "alice")
            self.bob = self._user(db, "bob")
            self.carol = self._user(db, "carol")
            self.dave = self._user(db, "dave")
            self.erin = self._user(db, "erin")

            self.org_a = self._org(db, "Org A", "org-a", self.alice)
            self.org_b = self._org(db, "Org B", "org-b", self.bob)
            self._member(db, self.org_a, self.carol, OrganizationRole.VIEWER)
            self._member(db, self.org_a, self.dave, OrganizationRole.DEVELOPER)
            self._member(db, self.org_a, self.erin, OrganizationRole.ADMIN)

            self.repo_a = self._repo(db, self.org_a, "acme", "repo-a")
            self.repo_b = self._repo(db, self.org_b, "other", "repo-b")

            self.tokens = {
                user.login: self._session(db, user)
                for user in (self.alice, self.bob, self.carol, self.dave, self.erin)
            }
            db.commit()

    @staticmethod
    def _user(db: Session, login: str) -> User:
        user = User(github_user_id=abs(hash(login)) % 10_000_000, login=login, name=login)
        db.add(user)
        db.flush()
        return user

    @staticmethod
    def _org(db: Session, name: str, slug: str, owner: User) -> Organization:
        org = Organization(
            name=name,
            slug=slug,
            github_account_id=abs(hash(slug)) % 10_000_000,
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
    def _repo(db: Session, org: Organization, owner: str, name: str) -> Repository:
        installation = GithubInstallation(
            organization_id=org.id,
            installation_id=abs(hash(org.slug)) % 10_000_000,
            account_login=owner,
            account_type=AccountType.ORGANIZATION,
        )
        db.add(installation)
        db.flush()
        repo = Repository(
            installation_id=installation.id,
            github_repository_id=abs(hash(name)) % 10_000_000,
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


# --- authentication required -------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/organizations",
        "/api/v1/repositories/{repo}",
    ],
)
def test_protected_endpoints_reject_anonymous(
    api_client: TestClient, world: World, path: str
) -> None:
    resolved = path.format(repo=world.repo_a.id)
    response = api_client.get(resolved)
    assert response.status_code == 401


def test_anonymous_cannot_mutate_repository(api_client: TestClient, world: World) -> None:
    response = api_client.patch(
        f"/api/v1/repositories/{world.repo_a.id}", json={"monitoring_enabled": True}
    )
    assert response.status_code == 401


# --- cross-tenant (IDOR) -----------------------------------------------------


def test_org_list_only_contains_own_organizations(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.get("/api/v1/organizations")
    assert response.status_code == 200
    assert [org["slug"] for org in response.json()] == ["org-a"]


def test_cross_tenant_organization_access_returns_404(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.get(f"/api/v1/organizations/{world.org_b.id}")
    assert response.status_code == 404


def test_cross_tenant_member_list_returns_404(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.get(f"/api/v1/organizations/{world.org_b.id}/members")
    assert response.status_code == 404


def test_cross_tenant_repository_list_returns_404(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.get(f"/api/v1/organizations/{world.org_b.id}/repositories")
    assert response.status_code == 404


def test_cross_tenant_repository_read_returns_404(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.get(f"/api/v1/repositories/{world.repo_b.id}")
    assert response.status_code == 404


def test_cross_tenant_repository_update_returns_404(
    api_client: TestClient, world: World, db_factory: sessionmaker[Session]
) -> None:
    _as(api_client, world, "alice")
    response = api_client.patch(
        f"/api/v1/repositories/{world.repo_b.id}", json={"monitoring_enabled": True}
    )
    assert response.status_code == 404
    with db_factory() as db:
        repo = db.get(Repository, world.repo_b.id)
        assert repo is not None
        assert repo.monitoring_enabled is False


def test_cross_tenant_role_change_returns_404(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.patch(
        f"/api/v1/organizations/{world.org_b.id}/members/{world.bob.id}",
        json={"role": "viewer"},
    )
    assert response.status_code == 404


# --- role permissions --------------------------------------------------------


def test_member_can_read_organization_and_repository(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "carol")  # viewer
    assert api_client.get(f"/api/v1/organizations/{world.org_a.id}").status_code == 200
    assert api_client.get(f"/api/v1/organizations/{world.org_a.id}/members").status_code == 200
    repos = api_client.get(f"/api/v1/organizations/{world.org_a.id}/repositories")
    assert repos.status_code == 200
    assert [r["full_name"] for r in repos.json()] == ["acme/repo-a"]
    assert api_client.get(f"/api/v1/repositories/{world.repo_a.id}").status_code == 200


def test_viewer_cannot_update_repository(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "carol")
    response = api_client.patch(
        f"/api/v1/repositories/{world.repo_a.id}", json={"monitoring_enabled": True}
    )
    assert response.status_code == 403


def test_developer_can_update_repository(
    api_client: TestClient, world: World, db_factory: sessionmaker[Session]
) -> None:
    _as(api_client, world, "dave")
    response = api_client.patch(
        f"/api/v1/repositories/{world.repo_a.id}", json={"monitoring_enabled": True}
    )
    assert response.status_code == 200
    assert response.json()["monitoring_enabled"] is True
    with db_factory() as db:
        repo = db.get(Repository, world.repo_a.id)
        assert repo is not None
        assert repo.monitoring_enabled is True


def test_developer_cannot_manage_members(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "dave")
    response = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.carol.id}",
        json={"role": "developer"},
    )
    assert response.status_code == 403


def test_admin_can_change_developer_role(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "erin")
    response = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.dave.id}",
        json={"role": "viewer"},
    )
    assert response.status_code == 200
    assert response.json()["role"] == "viewer"


def test_admin_cannot_modify_owner(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "erin")
    response = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.alice.id}",
        json={"role": "viewer"},
    )
    assert response.status_code == 403


def test_admin_cannot_grant_owner_or_admin(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "erin")
    for role in ("owner", "admin"):
        response = api_client.patch(
            f"/api/v1/organizations/{world.org_a.id}/members/{world.carol.id}",
            json={"role": role},
        )
        assert response.status_code == 403


def test_owner_can_promote_member(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.dave.id}",
        json={"role": "admin"},
    )
    assert response.status_code == 200
    assert response.json()["role"] == "admin"


def test_last_owner_cannot_be_demoted_or_removed(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    demote = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.alice.id}",
        json={"role": "admin"},
    )
    assert demote.status_code == 409

    remove = api_client.delete(f"/api/v1/organizations/{world.org_a.id}/members/{world.alice.id}")
    assert remove.status_code == 409


def test_owner_can_demote_when_another_owner_exists(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    promote = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.dave.id}",
        json={"role": "owner"},
    )
    assert promote.status_code == 200
    demote = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.alice.id}",
        json={"role": "admin"},
    )
    assert demote.status_code == 200


def test_admin_can_remove_developer(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "erin")
    response = api_client.delete(f"/api/v1/organizations/{world.org_a.id}/members/{world.dave.id}")
    assert response.status_code == 204


# --- mass assignment ---------------------------------------------------------


def test_repository_update_rejects_extra_fields(
    api_client: TestClient, world: World, db_factory: sessionmaker[Session]
) -> None:
    _as(api_client, world, "alice")
    response = api_client.patch(
        f"/api/v1/repositories/{world.repo_a.id}",
        json={"monitoring_enabled": True, "installation_id": str(world.repo_b.installation_id)},
    )
    assert response.status_code == 422
    with db_factory() as db:
        repo = db.get(Repository, world.repo_a.id)
        assert repo is not None
        assert repo.installation_id != world.repo_b.installation_id
        assert repo.monitoring_enabled is False


def test_member_role_update_rejects_extra_fields(api_client: TestClient, world: World) -> None:
    _as(api_client, world, "alice")
    response = api_client.patch(
        f"/api/v1/organizations/{world.org_a.id}/members/{world.dave.id}",
        json={"role": "viewer", "organization_id": str(world.org_b.id)},
    )
    assert response.status_code == 422
