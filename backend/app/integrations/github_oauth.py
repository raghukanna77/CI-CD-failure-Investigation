"""GitHub OAuth web flow client.

Only the three calls needed for sign-in are implemented. The client is
injectable so tests exercise the full callback flow with a fake GitHub and no
network access. Access tokens are never logged or returned to callers other
than the auth service, which uses them once to read the profile and discards
them.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from app.core.exceptions import UpstreamServiceError

AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
CODE_EXCHANGE_URL = "https://github.com/login/oauth/access_token"
USER_URL = "https://api.github.com/user"
EMAILS_URL = "https://api.github.com/user/emails"
GITHUB_API_VERSION = "2022-11-28"
TIMEOUT_SECONDS = 10.0
# read:user for the profile; user:email to read a verified email when the
# public profile email is null. No repository scope is requested here - repo
# access comes from the GitHub App installation (Phase 4).
OAUTH_SCOPE = "read:user user:email"


@dataclass(frozen=True)
class GitHubUserProfile:
    id: int
    login: str
    name: str | None
    email: str | None
    avatar_url: str | None


class GitHubOAuthClient:
    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._http = http_client

    def build_authorize_url(self, state: str) -> str:
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect_uri,
                "scope": OAUTH_SCOPE,
                "state": state,
            }
        )
        return f"{AUTHORIZE_URL}?{query}"

    def exchange_code(self, code: str) -> str:
        data = {
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "code": code,
            "redirect_uri": self._redirect_uri,
        }
        response = self._request(
            "POST",
            CODE_EXCHANGE_URL,
            data=data,
            headers={"Accept": "application/json"},
        )
        if response.status_code != 200:
            raise UpstreamServiceError("GitHub rejected the authorization code.")
        payload = self._parse_json(response)
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise UpstreamServiceError("GitHub rejected the authorization code.")
        return token

    def fetch_profile(self, access_token: str) -> GitHubUserProfile:
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {access_token}",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        }
        response = self._request("GET", USER_URL, headers=headers)
        if response.status_code != 200:
            raise UpstreamServiceError("GitHub user profile could not be retrieved.")
        data = self._parse_json(response)
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("id"), int)
            or not isinstance(data.get("login"), str)
        ):
            raise UpstreamServiceError("GitHub returned an unexpected profile payload.")

        email = data.get("email")
        if not email:
            email = self._fetch_primary_email(headers)

        return GitHubUserProfile(
            id=data["id"],
            login=str(data["login"]),
            name=data.get("name"),
            email=email,
            avatar_url=data.get("avatar_url"),
        )

    def _fetch_primary_email(self, headers: dict[str, str]) -> str | None:
        try:
            response = self._request("GET", EMAILS_URL, headers=headers)
        except UpstreamServiceError:
            return None
        if response.status_code != 200:
            return None
        emails = self._parse_json(response)
        if not isinstance(emails, list):
            return None
        for entry in emails:
            if isinstance(entry, dict) and entry.get("primary") and entry.get("verified"):
                value = entry.get("email")
                return value if isinstance(value, str) else None
        return None

    @staticmethod
    def _parse_json(response: httpx.Response) -> object:
        try:
            return response.json()
        except ValueError as exc:
            raise UpstreamServiceError("GitHub returned a non-JSON response.") from exc

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            if self._http is not None:
                return self._http.request(method, url, timeout=TIMEOUT_SECONDS, **kwargs)
            with httpx.Client(timeout=TIMEOUT_SECONDS) as client:
                return client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            # Log the exception class only: httpx messages can include URLs
            # with query parameters.
            raise UpstreamServiceError("GitHub could not be reached.") from exc
