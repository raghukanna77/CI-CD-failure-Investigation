"""GitHub App installation linking, sync and unlink tests."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.dependencies import get_db
from app.integrations.github_app import RepositoryInfo
from app.main import create_app
from app.models import (
    AccountType,
    GithubInstallation,
    OAuthState,
    Organization,
    OrganizationMember,
    OrganizationRole,
    Repository,
    User,
    UserSession,
)
from app.security.crypto import encrypt_secret
from app.security.tokens import generate_token, hash_token
from tests.fakes import FAKE_USER_TOKEN, FakeGitHubAppClient

SESSION_COOKIE = "cifi_session"
INSTALL_STATE_COOKIE = "cifi_install_state"
INSTALL_STATE_PATH = "/api/v1/github"


@dataclass
class Scenario:
    org_id: uuid.UUID
    other_org_id: uuid.UUID
    user_ids: dict[str, uuid.UUID]
    tokens: dict[str, str]


def _session_token(db: Session, user: User, *, secret_key: str) -> str:
    raw = generate_token()
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(raw),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            github_access_token_encrypted=encrypt_secret(FAKE_USER_TOKEN, secret_key=secret_key),
        )
    )
    return raw


@pytest.fixture
def scenario(db_factory: sessionmaker[Session], api_settings: Settings) -> Scenario:
    with db_factory() as db:
        users: dict[str, User] = {}
        for index, name in enumerate(("owner", "admin", "developer", "viewer", "outsider")):
            user = User(github_user_id=900_000 + index, login=name, name=name.title())
            db.add(user)
            db.flush()
            users[name] = user

        org = Organization(
            name="Acme",
            slug="acme",
            github_account_id=990_001,
            created_by_user_id=users["owner"].id,
        )
        other = Organization(
            name="Other",
            slug="other",
            github_account_id=990_002,
            created_by_user_id=users["outsider"].id,
        )
        db.add_all([org, other])
        db.flush()

        memberships = {
            "owner": OrganizationRole.OWNER,
            "admin": OrganizationRole.ADMIN,
            "developer": OrganizationRole.DEVELOPER,
            "viewer": OrganizationRole.VIEWER,
        }
        for name, role in memberships.items():
            db.add(OrganizationMember(organization_id=org.id, user_id=users[name].id, role=role))
        db.add(
            OrganizationMember(
                organization_id=other.id,
                user_id=users["outsider"].id,
                role=OrganizationRole.OWNER,
            )
        )
        db.flush()

        tokens = {
            name: _session_token(db, user, secret_key=api_settings.secret_key_value)
            for name, user in users.items()
        }
        db.commit()
        return Scenario(
            org_id=org.id,
            other_org_id=other.id,
            user_ids={name: user.id for name, user in users.items()},
            tokens=tokens,
        )


def _as(client: TestClient, scenario: Scenario, role: str) -> TestClient:
    client.cookies.set(SESSION_COOKIE, scenario.tokens[role], path="/")
    csrf = client.get("/api/v1/auth/csrf")
    assert csrf.status_code == 204
    client.headers["X-CSRF-Token"] = csrf.headers["x-csrf-token"]
    return client


def _start_install(client: TestClient, org_id: uuid.UUID) -> tuple[str, str]:
    response = client.post(f"/api/v1/organizations/{org_id}/github/installations/start")
    assert response.status_code == 200
    state = client.cookies.get(INSTALL_STATE_COOKIE) or ""
    return response.json()["install_url"], state


def _callback(
    client: TestClient,
    state: str | None,
    *,
    installation_id: int | None = 9001,
    setup_action: str | None = "install",
    code: str | None = None,
):
    params: dict[str, str] = {}
    if installation_id is not None:
        params["installation_id"] = str(installation_id)
    if setup_action is not None:
        params["setup_action"] = setup_action
    if state is not None:
        params["state"] = state
    return client.get("/api/v1/github/install/callback", params=params, follow_redirects=False)


def _repo(github_id: int, name: str, *, owner: str = "acme") -> RepositoryInfo:
    return RepositoryInfo(
        github_repository_id=github_id,
        owner_login=owner,
        name=name,
        full_name=f"{owner}/{name}",
        default_branch="main",
        language="Python",
        private=True,
        archived=False,
    )


def _install(
    client: TestClient,
    scenario: Scenario,
    app_client: FakeGitHubAppClient,
    *,
    installation_id: int = 9001,
    repositories: list[RepositoryInfo] | None = None,
) -> None:
    app_client.add_installation(
        installation_id,
        account_login="acme",
        repositories=repositories or [_repo(101, "api"), _repo(102, "web")],
    )
    _as(client, scenario, "owner")
    _, state = _start_install(client, scenario.org_id)
    response = _callback(client, state, installation_id=installation_id)
    assert response.status_code == 302


# --- start flow --------------------------------------------------------------


def test_start_requires_authentication(api_client: TestClient, scenario: Scenario) -> None:
    response = api_client.post(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/start"
    )
    assert response.status_code == 401


def test_start_requires_admin_role(api_client: TestClient, scenario: Scenario) -> None:
    for role in ("viewer", "developer"):
        _as(api_client, scenario, role)
        response = api_client.post(
            f"/api/v1/organizations/{scenario.org_id}/github/installations/start"
        )
        assert response.status_code == 403, role
    for role in ("admin", "owner"):
        _as(api_client, scenario, role)
        response = api_client.post(
            f"/api/v1/organizations/{scenario.org_id}/github/installations/start"
        )
        assert response.status_code == 200, role


def test_start_cross_tenant_returns_404(api_client: TestClient, scenario: Scenario) -> None:
    _as(api_client, scenario, "outsider")
    response = api_client.post(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/start"
    )
    assert response.status_code == 404


def test_start_returns_install_url_and_sets_protected_state_cookie(
    api_client: TestClient,
    scenario: Scenario,
    db_factory: sessionmaker[Session],
) -> None:
    _as(api_client, scenario, "admin")
    response = api_client.post(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/start"
    )

    assert response.status_code == 200
    install_url = response.json()["install_url"]
    assert install_url.startswith(
        "https://github.com/apps/ci-failure-investigator/installations/new?"
    )
    state = api_client.cookies.get(INSTALL_STATE_COOKIE)
    assert state
    assert f"state={state}" in install_url

    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    assert "path=/api/v1/github" in set_cookie

    with db_factory() as db:
        row = db.scalar(select(OAuthState))
        assert row is not None
        assert row.state_hash == hash_token(state)
        assert state not in row.state_hash
        assert row.user_id == scenario.user_ids["admin"]
        assert row.organization_id == scenario.org_id
        assert row.consumed_at is None


def test_start_returns_503_when_app_not_configured(
    api_settings: Settings,
    db_factory: sessionmaker[Session],
    scenario: Scenario,
) -> None:
    settings = api_settings.model_copy(
        update={
            "github_app_id": None,
            "github_app_slug": None,
            "github_app_private_key": None,
            "github_app_private_key_path": None,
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
    with TestClient(app) as client:
        client.cookies.set(SESSION_COOKIE, scenario.tokens["owner"], path="/")
        csrf = client.get("/api/v1/auth/csrf")
        client.headers["X-CSRF-Token"] = csrf.headers["x-csrf-token"]
        response = client.post(
            f"/api/v1/organizations/{scenario.org_id}/github/installations/start"
        )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "github_app_not_configured"


# --- callback flow -----------------------------------------------------------


def test_callback_links_installation_and_repositories(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.add_installation(
        9001,
        account_login="acme",
        repositories=[_repo(101, "api"), _repo(102, "web")],
    )
    _as(api_client, scenario, "owner")
    _, state = _start_install(api_client, scenario.org_id)

    response = _callback(api_client, state)

    assert response.status_code == 302
    assert response.headers["location"] == (
        f"http://localhost:5173/organizations/{scenario.org_id}/github"
    )
    set_cookie = response.headers["set-cookie"].lower()
    assert "cifi_install_state" in set_cookie
    assert "max-age=0" in set_cookie

    with db_factory() as db:
        installation = db.scalar(select(GithubInstallation))
        assert installation is not None
        assert installation.installation_id == 9001
        assert installation.organization_id == scenario.org_id
        assert installation.account_login == "acme"
        assert installation.account_type is AccountType.ORGANIZATION

        repos = db.scalars(select(Repository).order_by(Repository.full_name)).all()
        assert [repo.full_name for repo in repos] == ["acme/api", "acme/web"]
        assert all(repo.monitoring_enabled is False for repo in repos)

        oauth_state = db.scalar(select(OAuthState))
        assert oauth_state is not None
        assert oauth_state.consumed_at is not None


def test_callback_requires_authentication(api_client: TestClient, scenario: Scenario) -> None:
    response = _callback(api_client, "some-state")
    assert response.status_code == 401


def test_callback_rejects_missing_state_cookie(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.add_installation(9001)
    _as(api_client, scenario, "owner")
    _, state = _start_install(api_client, scenario.org_id)
    api_client.cookies.delete(INSTALL_STATE_COOKIE, path=INSTALL_STATE_PATH)

    response = _callback(api_client, state)

    assert response.status_code == 400
    with db_factory() as db:
        assert db.scalar(select(GithubInstallation)) is None


def test_callback_rejects_mismatched_state(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.add_installation(9001)
    _as(api_client, scenario, "owner")
    _start_install(api_client, scenario.org_id)

    response = _callback(api_client, "attacker-state")

    assert response.status_code == 400
    with db_factory() as db:
        assert db.scalar(select(GithubInstallation)) is None


def test_callback_state_is_single_use(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.add_installation(9001)
    _as(api_client, scenario, "owner")
    _, state = _start_install(api_client, scenario.org_id)
    assert _callback(api_client, state).status_code == 302

    api_client.cookies.set(INSTALL_STATE_COOKIE, state, path=INSTALL_STATE_PATH)
    replay = _callback(api_client, state)

    assert replay.status_code == 400
    with db_factory() as db:
        assert len(db.scalars(select(GithubInstallation)).all()) == 1


def test_callback_rejects_expired_state(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.add_installation(9001)
    _as(api_client, scenario, "owner")
    _, state = _start_install(api_client, scenario.org_id)
    with db_factory() as db:
        row = db.scalar(select(OAuthState))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    assert _callback(api_client, state).status_code == 400


def test_callback_rejects_installation_user_cannot_access(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    # Installation 9002 exists on GitHub but is only visible to another token.
    github_app_client.add_installation(9002, visible_to={"gho_someone_else"})
    _as(api_client, scenario, "owner")
    _, state = _start_install(api_client, scenario.org_id)

    response = _callback(api_client, state, installation_id=9002)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    with db_factory() as db:
        assert db.scalar(select(GithubInstallation)) is None


def test_callback_rejects_installation_linked_to_another_organization(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.add_installation(9001)
    _as(api_client, scenario, "owner")
    _, state = _start_install(api_client, scenario.org_id)
    assert _callback(api_client, state).status_code == 302

    # A second organisation (owned by the same user so GitHub access passes)
    # tries to link the same installation id.
    with db_factory() as db:
        owner = db.get(User, scenario.user_ids["owner"])
        assert owner is not None
        second = Organization(
            name="Second",
            slug="second",
            github_account_id=990_003,
            created_by_user_id=owner.id,
        )
        db.add(second)
        db.flush()
        db.add(
            OrganizationMember(
                organization_id=second.id,
                user_id=owner.id,
                role=OrganizationRole.OWNER,
            )
        )
        db.commit()
        second_id = second.id

    _, second_state = _start_install(api_client, second_id)
    response = _callback(api_client, second_state, installation_id=9001)

    assert response.status_code == 409
    with db_factory() as db:
        assert len(db.scalars(select(GithubInstallation)).all()) == 1


def test_callback_rejects_invalid_setup_action(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    github_app_client.add_installation(9001)
    _as(api_client, scenario, "owner")
    _, state = _start_install(api_client, scenario.org_id)

    response = _callback(api_client, state, setup_action="delete")

    assert response.status_code == 400


def test_callback_rejects_missing_installation_id(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _as(api_client, scenario, "owner")
    _, state = _start_install(api_client, scenario.org_id)

    response = _callback(api_client, state, installation_id=None)

    assert response.status_code == 400


def test_callback_links_suspended_installation_without_fetching_repositories(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    github_app_client.add_installation(
        9003,
        suspended_at=datetime.now(UTC),
        repositories=[_repo(101, "api")],
    )
    _as(api_client, scenario, "owner")
    _, state = _start_install(api_client, scenario.org_id)

    response = _callback(api_client, state, installation_id=9003)

    assert response.status_code == 302
    with db_factory() as db:
        installation = db.scalar(select(GithubInstallation))
        assert installation is not None
        assert installation.suspended_at is not None
        assert db.scalars(select(Repository)).all() == []


# --- listing -----------------------------------------------------------------


def test_list_installations_returns_repositories_for_viewer(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _install(api_client, scenario, github_app_client)
    _as(api_client, scenario, "viewer")

    response = api_client.get(f"/api/v1/organizations/{scenario.org_id}/github/installations")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["installation_id"] == 9001
    assert [repo["full_name"] for repo in body[0]["repositories"]] == [
        "acme/api",
        "acme/web",
    ]
    assert "ghs_fake" not in response.text
    assert "gho_fake" not in response.text
    assert "access_token" not in response.text


def test_list_installations_cross_tenant_returns_404(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _install(api_client, scenario, github_app_client)
    _as(api_client, scenario, "outsider")

    response = api_client.get(f"/api/v1/organizations/{scenario.org_id}/github/installations")
    assert response.status_code == 404


def test_list_installations_requires_authentication(
    api_client: TestClient, scenario: Scenario
) -> None:
    response = api_client.get(f"/api/v1/organizations/{scenario.org_id}/github/installations")
    assert response.status_code == 401


# --- sync --------------------------------------------------------------------


def test_sync_refreshes_repositories_and_preserves_monitoring(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    _install(api_client, scenario, github_app_client)
    with db_factory() as db:
        api_repo = db.scalar(select(Repository).where(Repository.name == "api"))
        assert api_repo is not None
        api_repo.monitoring_enabled = True
        db.commit()

    github_app_client.repositories[9001] = [
        _repo(101, "api", owner="acme-inc"),
        _repo(103, "worker"),
    ]
    _as(api_client, scenario, "admin")
    response = api_client.post(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/9001/sync"
    )

    assert response.status_code == 200
    body = response.json()
    by_name = {repo["name"]: repo for repo in body["repositories"]}
    assert set(by_name) == {"api", "worker"}
    assert by_name["api"]["full_name"] == "acme-inc/api"
    assert by_name["api"]["monitoring_enabled"] is True
    assert by_name["worker"]["monitoring_enabled"] is False
    assert "ghs_fake" not in response.text
    with db_factory() as db:
        names = {repo.name for repo in db.scalars(select(Repository)).all()}
        assert names == {"api", "worker"}


def test_sync_requires_admin_role(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _install(api_client, scenario, github_app_client)
    for role in ("viewer", "developer"):
        _as(api_client, scenario, role)
        response = api_client.post(
            f"/api/v1/organizations/{scenario.org_id}/github/installations/9001/sync"
        )
        assert response.status_code == 403, role


def test_sync_cross_tenant_returns_404(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _install(api_client, scenario, github_app_client)
    _as(api_client, scenario, "outsider")
    response = api_client.post(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/9001/sync"
    )
    assert response.status_code == 404


def test_sync_unknown_installation_returns_404(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _install(api_client, scenario, github_app_client)
    _as(api_client, scenario, "admin")
    response = api_client.post(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/9999/sync"
    )
    assert response.status_code == 404


def test_sync_rejects_user_without_github_access(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _install(api_client, scenario, github_app_client)
    github_app_client.user_installation_access[FAKE_USER_TOKEN] = set()
    _as(api_client, scenario, "admin")

    response = api_client.post(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/9001/sync"
    )

    assert response.status_code == 403


def test_sync_marks_suspended_installation(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _install(api_client, scenario, github_app_client)
    github_app_client.add_installation(9001, suspended_at=datetime.now(UTC))
    _as(api_client, scenario, "admin")

    response = api_client.post(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/9001/sync"
    )

    assert response.status_code == 200
    assert response.json()["suspended_at"] is not None


# --- unlink ------------------------------------------------------------------


def test_unlink_requires_owner(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _install(api_client, scenario, github_app_client)
    for role in ("viewer", "developer", "admin"):
        _as(api_client, scenario, role)
        response = api_client.delete(
            f"/api/v1/organizations/{scenario.org_id}/github/installations/9001"
        )
        assert response.status_code == 403, role


def test_owner_unlink_removes_installation_and_repositories(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
    db_factory: sessionmaker[Session],
) -> None:
    _install(api_client, scenario, github_app_client)
    _as(api_client, scenario, "owner")

    response = api_client.delete(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/9001"
    )

    assert response.status_code == 204
    with db_factory() as db:
        assert db.scalars(select(GithubInstallation)).all() == []
        assert db.scalars(select(Repository)).all() == []


def test_unlink_cross_tenant_returns_404(
    api_client: TestClient,
    scenario: Scenario,
    github_app_client: FakeGitHubAppClient,
) -> None:
    _install(api_client, scenario, github_app_client)
    _as(api_client, scenario, "outsider")
    response = api_client.delete(
        f"/api/v1/organizations/{scenario.org_id}/github/installations/9001"
    )
    assert response.status_code == 404
