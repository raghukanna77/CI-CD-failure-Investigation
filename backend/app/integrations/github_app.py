"""GitHub App authentication and REST API client.

Security properties:

* The App JWT is signed RS256 with the private key and lives 9 minutes
  (GitHub's maximum is 10). It is generated per request and never stored.
* Installation access tokens are short-lived, cached in memory only until
  shortly before expiry, and never logged or returned by API schemas.
* Retries are bounded and only apply to transient failures (network errors,
  5xx, short rate-limit waits). Rate limits with long waits fail fast with a
  503 instead of blocking a worker.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import jwt

from app.core.exceptions import (
    NotFoundError,
    UpstreamRateLimitError,
    UpstreamServiceError,
)

logger = logging.getLogger(__name__)

GITHUB_API_VERSION = "2022-11-28"
APP_JWT_TTL_SECONDS = 540  # GitHub allows at most 600
BACKOFF_BASE_SECONDS = 0.5
MAX_RATE_LIMIT_WAIT_SECONDS = 10.0
MAX_PAGES = 50
PER_PAGE = 100


@dataclass(frozen=True)
class InstallationToken:
    value: str
    expires_at: datetime


@dataclass(frozen=True)
class InstallationInfo:
    id: int
    account_login: str
    account_type: str
    suspended_at: datetime | None


@dataclass(frozen=True)
class RepositoryInfo:
    github_repository_id: int
    owner_login: str
    name: str
    full_name: str
    default_branch: str | None
    language: str | None
    private: bool
    archived: bool


def build_app_jwt(app_id: int, private_key_pem: str, *, now: datetime | None = None) -> str:
    current = now or datetime.now(UTC)
    payload = {
        "iat": int((current - timedelta(seconds=60)).timestamp()),
        "exp": int((current + timedelta(seconds=APP_JWT_TTL_SECONDS)).timestamp()),
        "iss": str(app_id),
    }
    return jwt.encode(payload, private_key_pem, algorithm="RS256")


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class GitHubAppClient:
    def __init__(
        self,
        *,
        app_id: int,
        private_key_pem: str,
        base_url: str = "https://api.github.com",
        http_client: httpx.Client | None = None,
        max_retries: int = 3,
        timeout_seconds: float = 10.0,
        refresh_margin_seconds: int = 300,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._app_id = app_id
        self._private_key_pem = private_key_pem
        self._base_url = base_url.rstrip("/")
        self._http = http_client
        self._max_retries = max_retries
        self._timeout = timeout_seconds
        self._refresh_margin = refresh_margin_seconds
        self._sleep = sleep
        self._clock = clock or (lambda: datetime.now(UTC))
        self._token_cache: dict[int, InstallationToken] = {}
        self._token_lock = threading.Lock()

    # --- low level ---------------------------------------------------------

    def _app_headers(self) -> dict[str, str]:
        token = build_app_jwt(self._app_id, self._private_key_pem, now=self._clock())
        return {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        }

    def _token_headers(self, token: str) -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        }

    def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        if self._http is not None:
            return self._http.request(method, url, timeout=self._timeout, **kwargs)
        with httpx.Client(timeout=self._timeout) as client:
            return client.request(method, url, **kwargs)

    @staticmethod
    def _parse_json(response: httpx.Response) -> object:
        try:
            return response.json()
        except ValueError as exc:
            raise UpstreamServiceError("GitHub returned a non-JSON response.") from exc

    def _request(
        self, method: str, path: str, *, headers: dict[str, str], params: dict | None = None
    ) -> httpx.Response:
        url = f"{self._base_url}{path}"
        attempt = 0
        while True:
            try:
                response = self._send(method, url, headers=headers, params=params)
            except httpx.HTTPError as exc:
                if attempt >= self._max_retries:
                    raise UpstreamServiceError("GitHub API could not be reached.") from exc
                self._sleep(self._backoff(attempt))
                attempt += 1
                continue

            if self._is_rate_limited(response):
                wait = self._rate_limit_wait(response)
                if (
                    wait is None
                    or wait > MAX_RATE_LIMIT_WAIT_SECONDS
                    or attempt >= self._max_retries
                ):
                    raise UpstreamRateLimitError()
                self._sleep(wait)
                attempt += 1
                continue

            if response.status_code >= 500:
                if attempt >= self._max_retries:
                    raise UpstreamServiceError("GitHub API returned a server error.")
                self._sleep(self._backoff(attempt))
                attempt += 1
                continue

            return response

    @staticmethod
    def _backoff(attempt: int) -> float:
        return min(BACKOFF_BASE_SECONDS * (2**attempt), 8.0)

    @staticmethod
    def _is_rate_limited(response: httpx.Response) -> bool:
        if response.status_code == 429:
            return True
        if response.status_code == 403:
            remaining = response.headers.get("x-ratelimit-remaining")
            return remaining == "0" or "retry-after" in response.headers
        return False

    def _rate_limit_wait(self, response: httpx.Response) -> float | None:
        retry_after = response.headers.get("retry-after")
        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                return None
        reset = response.headers.get("x-ratelimit-reset")
        if reset is not None:
            try:
                return max(0.0, float(reset) - self._clock().timestamp())
            except ValueError:
                return None
        return None

    # --- App-level calls ---------------------------------------------------

    def get_installation(self, installation_id: int) -> InstallationInfo:
        response = self._request(
            "GET",
            f"/app/installations/{installation_id}",
            headers=self._app_headers(),
        )
        if response.status_code == 404:
            raise NotFoundError("GitHub installation not found.")
        if response.status_code in (401, 403):
            raise UpstreamServiceError("GitHub rejected the App authentication.")
        if response.status_code != 200:
            raise UpstreamServiceError("GitHub returned an unexpected response.")
        payload = self._parse_json(response)
        account = payload.get("account") if isinstance(payload, dict) else None
        if not isinstance(payload, dict) or not isinstance(account, dict):
            raise UpstreamServiceError("GitHub returned an unexpected installation payload.")
        return InstallationInfo(
            id=int(payload["id"]),
            account_login=str(account.get("login", "")),
            account_type=str(account.get("type", "Organization")),
            suspended_at=_parse_datetime(payload.get("suspended_at")),
        )

    def create_installation_token(self, installation_id: int) -> InstallationToken:
        response = self._request(
            "POST",
            f"/app/installations/{installation_id}/access_tokens",
            headers=self._app_headers(),
        )
        if response.status_code == 404:
            raise NotFoundError("GitHub installation not found.")
        if response.status_code in (401, 403):
            raise UpstreamServiceError("GitHub rejected the installation token request.")
        if response.status_code not in (200, 201):
            raise UpstreamServiceError("GitHub returned an unexpected response.")
        payload = self._parse_json(response)
        if not isinstance(payload, dict):
            raise UpstreamServiceError("GitHub did not return an installation token.")
        token = payload.get("token")
        if not isinstance(token, str) or not token:
            raise UpstreamServiceError("GitHub did not return an installation token.")
        expires_at = _parse_datetime(payload.get("expires_at")) or (
            self._clock() + timedelta(minutes=55)
        )
        return InstallationToken(value=token, expires_at=expires_at)

    def get_installation_token(self, installation_id: int) -> str:
        with self._token_lock:
            now = self._clock()
            cached = self._token_cache.get(installation_id)
            if (
                cached is not None
                and cached.expires_at - timedelta(seconds=self._refresh_margin) > now
            ):
                return cached.value
            token = self.create_installation_token(installation_id)
            self._token_cache[installation_id] = token
            return token.value

    def invalidate_token(self, installation_id: int) -> None:
        with self._token_lock:
            self._token_cache.pop(installation_id, None)

    # --- Installation-level calls -----------------------------------------

    def _paginated_items(self, path: str, *, headers: dict[str, str], key: str) -> list[dict]:
        items: list[dict] = []
        for page in range(1, MAX_PAGES + 1):
            response = self._request(
                "GET",
                path,
                headers=headers,
                params={"per_page": PER_PAGE, "page": page},
            )
            if response.status_code in (401, 403):
                raise UpstreamServiceError("GitHub rejected the token for this request.")
            if response.status_code != 200:
                raise UpstreamServiceError("GitHub returned an unexpected response.")
            payload = self._parse_json(response)
            if not isinstance(payload, dict):
                raise UpstreamServiceError("GitHub returned an unexpected list payload.")
            page_items = payload.get(key)
            if not isinstance(page_items, list):
                raise UpstreamServiceError("GitHub returned an unexpected list payload.")
            items.extend(item for item in page_items if isinstance(item, dict))
            total = payload.get("total_count")
            if len(page_items) < PER_PAGE or (isinstance(total, int) and len(items) >= total):
                return items
        # Returning a partial list would make a sync delete repositories that
        # merely fell beyond the page cap, so fail explicitly instead.
        raise UpstreamServiceError("GitHub returned more items than can be synchronised.")

    def list_installation_repositories(self, installation_id: int) -> list[RepositoryInfo]:
        token = self.get_installation_token(installation_id)
        raw = self._paginated_items(
            "/installation/repositories",
            headers=self._token_headers(token),
            key="repositories",
        )
        repositories: list[RepositoryInfo] = []
        for item in raw:
            owner_raw = item.get("owner")
            owner: dict = owner_raw if isinstance(owner_raw, dict) else {}
            repositories.append(
                RepositoryInfo(
                    github_repository_id=int(item["id"]),
                    owner_login=str(owner.get("login", "")),
                    name=str(item.get("name", "")),
                    full_name=str(item.get("full_name", "")),
                    default_branch=item.get("default_branch"),
                    language=item.get("language"),
                    private=bool(item.get("private", True)),
                    archived=bool(item.get("archived", False)),
                )
            )
        return repositories

    def list_user_installations(self, user_token: str) -> set[int]:
        raw = self._paginated_items(
            "/user/installations",
            headers=self._token_headers(user_token),
            key="installations",
        )
        return {int(item["id"]) for item in raw if "id" in item}
