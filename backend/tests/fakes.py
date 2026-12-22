"""Test doubles for external services."""

from __future__ import annotations

from app.core.exceptions import UpstreamServiceError
from app.integrations.github_oauth import GitHubUserProfile

DEFAULT_PROFILE = GitHubUserProfile(
    id=4242,
    login="octocat",
    name="The Octocat",
    email="octocat@example.com",
    avatar_url="https://avatars.example/octocat.png",
)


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
        return "gho_fake_access_token"

    def fetch_profile(self, access_token: str) -> GitHubUserProfile:
        if access_token != "gho_fake_access_token":
            raise UpstreamServiceError("GitHub user profile could not be retrieved.")
        return self.profile
