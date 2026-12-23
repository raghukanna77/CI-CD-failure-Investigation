"""OAuth login, session lifecycle and authentication tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.dependencies import get_db
from app.main import create_app
from app.models import OAuthState, Organization, OrganizationMember, User, UserSession
from app.security.tokens import hash_token
from tests.fakes import FakeGitHubOAuthClient

SESSION_COOKIE = "cifi_session"
STATE_COOKIE = "cifi_oauth_state"


def _start_login(client: TestClient) -> str:
    response = client.get("/api/v1/auth/github/login", follow_redirects=False)
    assert response.status_code == 302
    return client.cookies.get(STATE_COOKIE) or ""


def _complete_login(client: TestClient, state: str, code: str = "valid-code"):
    return client.get(
        f"/api/v1/auth/github/callback?code={code}&state={state}",
        follow_redirects=False,
    )


def _login(client: TestClient) -> None:
    state = _start_login(client)
    response = _complete_login(client, state)
    assert response.status_code == 302
    csrf = client.get("/api/v1/auth/csrf")
    assert csrf.status_code == 204
    client.headers["X-CSRF-Token"] = csrf.headers["x-csrf-token"]


def test_login_redirects_to_github_with_protected_state_cookie(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/auth/github/login", follow_redirects=False)

    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("https://github.com/login/oauth/authorize?")
    state = api_client.cookies.get(STATE_COOKIE)
    assert state
    assert f"state={state}" in location
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    assert "path=/api/v1/auth" in set_cookie


def test_callback_creates_user_organization_and_session(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    state = _start_login(api_client)
    response = _complete_login(api_client, state)

    assert response.status_code == 302
    assert response.headers["location"] == "http://localhost:5173"
    cookie_header = response.headers["set-cookie"].lower()
    assert "httponly" in cookie_header
    assert "samesite=lax" in cookie_header
    assert "path=/" in cookie_header
    assert api_client.cookies.get(SESSION_COOKIE)

    with db_factory() as db:
        user = db.scalar(select(User))
        assert user is not None
        assert user.github_user_id == 4242
        assert user.login == "octocat"
        assert user.last_login_at is not None

        organization = db.scalar(select(Organization))
        assert organization is not None
        assert organization.slug == "octocat"
        assert organization.github_account_id == 4242
        membership = db.scalar(select(OrganizationMember))
        assert membership is not None
        assert membership.role.value == "owner"

        session_row = db.scalar(select(UserSession))
        assert session_row is not None
        # Only the hash is stored, never the raw cookie value.
        raw_cookie = api_client.cookies.get(SESSION_COOKIE)
        assert raw_cookie
        assert session_row.token_hash == hash_token(raw_cookie)
        assert session_row.token_hash != raw_cookie
        assert session_row.revoked_at is None

        # State is single-use and marked consumed.
        oauth_state = db.scalar(select(OAuthState))
        assert oauth_state is not None
        assert oauth_state.consumed_at is not None


def test_me_returns_user_and_memberships(api_client: TestClient) -> None:
    _login(api_client)
    response = api_client.get("/api/v1/auth/me")

    assert response.status_code == 200
    body = response.json()
    assert body["user"]["login"] == "octocat"
    assert body["user"]["email"] == "octocat@example.com"
    assert len(body["memberships"]) == 1
    assert body["memberships"][0]["organization_slug"] == "octocat"
    assert body["memberships"][0]["role"] == "owner"


def test_me_requires_authentication(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_missing_state_cookie_is_rejected(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    state = _start_login(api_client)
    api_client.cookies.delete(STATE_COOKIE, path="/api/v1/auth")
    response = _complete_login(api_client, state)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"
    with db_factory() as db:
        assert db.scalar(select(UserSession)) is None


def test_mismatched_state_is_rejected(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    _start_login(api_client)
    response = _complete_login(api_client, "attacker-supplied-state")

    assert response.status_code == 400
    with db_factory() as db:
        assert db.scalar(select(UserSession)) is None


def test_state_replay_is_rejected(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    state = _start_login(api_client)
    first = _complete_login(api_client, state)
    assert first.status_code == 302

    # Re-send the same state; the cookie was deleted by the callback, so the
    # browser no longer has it. Simulate an attacker replaying both.
    api_client.cookies.set(STATE_COOKIE, state, path="/api/v1/auth")
    second = _complete_login(api_client, state)
    assert second.status_code == 400

    with db_factory() as db:
        assert len(db.scalars(select(UserSession)).all()) == 1


def test_expired_state_is_rejected(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    state = _start_login(api_client)
    with db_factory() as db:
        row = db.scalar(select(OAuthState))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    response = _complete_login(api_client, state)
    assert response.status_code == 400


def test_github_error_parameter_is_rejected(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/auth/github/callback?error=access_denied")
    assert response.status_code == 400


def test_invalid_authorization_code_returns_502(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    state = _start_login(api_client)
    response = _complete_login(api_client, state, code="invalid-code")

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "upstream_error"
    with db_factory() as db:
        assert db.scalar(select(UserSession)) is None


def test_logout_revokes_session_and_clears_cookie(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    _login(api_client)
    assert api_client.get("/api/v1/auth/me").status_code == 200

    response = api_client.post("/api/v1/auth/logout")
    assert response.status_code == 204

    with db_factory() as db:
        row = db.scalar(select(UserSession))
        assert row is not None
        assert row.revoked_at is not None
        assert row.github_access_token_encrypted is None

    # Even if a client kept the old cookie, it must be rejected.
    old_cookie = api_client.cookies.get(SESSION_COOKIE)
    api_client.cookies.set(SESSION_COOKIE, old_cookie or "x", path="/")
    assert api_client.get("/api/v1/auth/me").status_code == 401


def test_expired_session_is_rejected(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    _login(api_client)
    with db_factory() as db:
        row = db.scalar(select(UserSession))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    assert api_client.get("/api/v1/auth/me").status_code == 401


def test_forged_cookie_is_rejected(api_client: TestClient) -> None:
    api_client.cookies.set(SESSION_COOKIE, "not-a-real-session-token", path="/")
    response = api_client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_new_login_revokes_previous_session(api_client: TestClient) -> None:
    _login(api_client)
    first_cookie = api_client.cookies.get(SESSION_COOKIE)
    assert first_cookie

    # Log in again while still presenting the old cookie.
    state = _start_login(api_client)
    response = _complete_login(api_client, state)
    assert response.status_code == 302
    second_cookie = api_client.cookies.get(SESSION_COOKIE)
    assert second_cookie and second_cookie != first_cookie

    api_client.cookies.set(SESSION_COOKIE, first_cookie, path="/")
    assert api_client.get("/api/v1/auth/me").status_code == 401


def test_oauth_endpoints_report_503_when_not_configured(
    db_factory: sessionmaker[Session],
) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="postgresql+psycopg://cifi:pw@127.0.0.1:5432/cifi_test",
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
        response = client.get("/api/v1/auth/github/login", follow_redirects=False)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "oauth_not_configured"


def test_returning_user_is_not_duplicated(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    _login(api_client)
    _login(api_client)

    with db_factory() as db:
        users = db.scalars(select(User)).all()
        organizations = db.scalars(select(Organization)).all()
        assert len(users) == 1
        assert len(organizations) == 1


def test_second_user_gets_their_own_organization(
    api_client: TestClient,
    db_factory: sessionmaker[Session],
    github_client: FakeGitHubOAuthClient,
) -> None:
    _login(api_client)

    from app.integrations.github_oauth import GitHubUserProfile

    github_client.profile = GitHubUserProfile(
        id=7777,
        login="hubot",
        name="Hubot",
        email=None,
        avatar_url=None,
    )
    _login(api_client)

    with db_factory() as db:
        users = db.scalars(select(User).order_by(User.login)).all()
        assert [u.login for u in users] == ["hubot", "octocat"]
        orgs = db.scalars(select(Organization).order_by(Organization.slug)).all()
        assert [o.slug for o in orgs] == ["hubot", "octocat"]
        hubot = next(u for u in users if u.login == "hubot")
        membership = db.scalar(
            select(OrganizationMember).where(OrganizationMember.user_id == hubot.id)
        )
        assert membership is not None
        assert membership.role.value == "owner"


def test_session_token_is_not_exposed_in_me_response(api_client: TestClient) -> None:
    _login(api_client)
    token = api_client.cookies.get(SESSION_COOKIE)
    assert token
    body = api_client.get("/api/v1/auth/me").text
    assert token not in body


def test_github_access_token_is_stored_encrypted(
    api_client: TestClient, db_factory: sessionmaker[Session]
) -> None:
    from app.security.crypto import decrypt_secret

    _login(api_client)
    with db_factory() as db:
        row = db.scalar(select(UserSession))
        assert row is not None
        encrypted = row.github_access_token_encrypted
        assert encrypted is not None
        assert "gho_fake_access_token" not in encrypted
        assert (
            decrypt_secret(
                encrypted,
                secret_key="test-secret-key-for-encryption-only-not-production",
            )
            == "gho_fake_access_token"
        )


def test_uuid_user_id_is_serialised(api_client: TestClient) -> None:
    _login(api_client)
    user_id = api_client.get("/api/v1/auth/me").json()["user"]["id"]
    uuid.UUID(user_id)  # raises if not a valid UUID


def test_csrf_header_is_issued_only_for_authenticated_sessions(
    api_client: TestClient,
) -> None:
    unauthenticated = api_client.get("/api/v1/auth/csrf")
    assert unauthenticated.status_code == 401

    _login(api_client)
    response = api_client.get("/api/v1/auth/csrf")
    assert response.status_code == 204
    csrf_token = response.headers["x-csrf-token"]
    assert len(csrf_token) == 64
    assert response.headers["cache-control"] == "no-store"
    assert api_client.cookies.get(SESSION_COOKIE) not in (csrf_token or "")


def test_cookie_authenticated_mutations_require_matching_csrf_header(
    api_client: TestClient,
) -> None:
    _login(api_client)
    valid = api_client.headers.pop("X-CSRF-Token")

    missing = api_client.post("/api/v1/auth/logout")
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "csrf_failed"

    wrong = api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "wrong"})
    assert wrong.status_code == 403

    # GETs stay allowed without the header.
    assert api_client.get("/api/v1/auth/me").status_code == 200

    accepted = api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": valid})
    assert accepted.status_code == 204


def test_webhook_endpoint_is_exempt_from_session_csrf_check(
    api_client: TestClient,
) -> None:
    # Webhooks authenticate with HMAC, not session cookies. Even with a stale
    # session cookie present, the CSRF middleware must not mask the HMAC check.
    api_client.cookies.set(SESSION_COOKIE, "stale-cookie", path="/")
    response = api_client.post("/api/v1/webhooks/github", json={})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_signature"
