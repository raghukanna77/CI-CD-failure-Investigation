"""Test doubles for external services.

The fakes mirror the public method signatures of the real clients so the
production services are exercised end-to-end without network access.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.exceptions import ForbiddenError, NotFoundError, UpstreamServiceError
from app.integrations.github_app import InstallationInfo, InstallationToken, RepositoryInfo
from app.integrations.github_oauth import GitHubUserProfile

DEFAULT_PROFILE = GitHubUserProfile(
    id=4242,
    login="octocat",
    name="The Octocat",
    email="octocat@example.com",
    avatar_url="https://avatars.example/octocat.png",
)

FAKE_USER_TOKEN = "gho_fake_access_token"


class FakeGitHubOAuthClient:
    def __init__(self, profile: GitHubUserProfile | None = None) -> None:
        self.profile = profile or DEFAULT_PROFILE
        self.exchanged_codes: list[str] = []

    def build_authorize_url(self, state: str) -> str:
        return f"https://github.com/login/oauth/authorize?client_id=test&state={state}"

    def exchange_code(self, code: str) -> str:
        if code == "invalid-code":
            raise UpstreamServiceError("GitHub rejected the authorization code.")
        self.exchanged_codes.append(code)
        return FAKE_USER_TOKEN

    def fetch_profile(self, access_token: str) -> GitHubUserProfile:
        if access_token != FAKE_USER_TOKEN:
            raise UpstreamServiceError("GitHub user profile could not be retrieved.")
        return self.profile


class FakeGitHubAppClient:
    """In-memory GitHub App API double.

    Tests configure ``installations``, ``repositories`` and
    ``user_installation_access`` (mapping a user OAuth token to the
    installation ids it can see). Mutating methods raise if configured.
    """

    def __init__(self) -> None:
        self.installations: dict[int, InstallationInfo] = {}
        self.repositories: dict[int, list[RepositoryInfo]] = {}
        self.user_installation_access: dict[str, set[int]] = {FAKE_USER_TOKEN: set()}
        self.token_requests: list[int] = []
        self.fail_get_installation: Exception | None = None
        self.fail_list_repositories: Exception | None = None

    def add_installation(
        self,
        installation_id: int,
        *,
        account_login: str = "acme",
        account_type: str = "Organization",
        suspended_at: datetime | None = None,
        repositories: list[RepositoryInfo] | None = None,
        visible_to: set[str] | None = None,
    ) -> None:
        self.installations[installation_id] = InstallationInfo(
            id=installation_id,
            account_login=account_login,
            account_type=account_type,
            suspended_at=suspended_at,
        )
        self.repositories[installation_id] = list(repositories or [])
        for token in visible_to or {FAKE_USER_TOKEN}:
            self.user_installation_access.setdefault(token, set()).add(installation_id)

    def get_installation(self, installation_id: int) -> InstallationInfo:
        if self.fail_get_installation is not None:
            raise self.fail_get_installation
        info = self.installations.get(installation_id)
        if info is None:
            raise NotFoundError("GitHub installation not found.")
        return info

    def create_installation_token(self, installation_id: int) -> InstallationToken:
        self.token_requests.append(installation_id)
        if installation_id not in self.installations:
            raise NotFoundError("GitHub installation not found.")
        return InstallationToken(
            value=f"ghs_fake_{installation_id}",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )

    def get_installation_token(self, installation_id: int) -> str:
        return self.create_installation_token(installation_id).value

    def invalidate_token(self, installation_id: int) -> None:
        return None

    def list_installation_repositories(self, installation_id: int) -> list[RepositoryInfo]:
        if self.fail_list_repositories is not None:
            raise self.fail_list_repositories
        if installation_id not in self.repositories:
            raise NotFoundError("GitHub installation not found.")
        return list(self.repositories[installation_id])

    def list_user_installations(self, user_token: str) -> set[int]:
        if user_token not in self.user_installation_access:
            raise ForbiddenError("GitHub rejected the token for this request.")
        return set(self.user_installation_access[user_token])
