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
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlparse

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


@dataclass(frozen=True)
class LogDownload:
    content: bytes
    truncated: bool
    content_length: int | None


@dataclass(frozen=True)
class _StreamResult:
    status_code: int
    location: str | None
    content: bytes
    truncated: bool
    content_length: int | None
    rate_limited: bool
    retry_after: float | None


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
        return self._rate_limit_wait_from_headers(response.headers)

    def _rate_limit_wait_from_headers(self, headers: Mapping[str, str]) -> float | None:
        retry_after = headers.get("retry-after")
        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                return None
        reset = headers.get("x-ratelimit-reset")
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

    def _paginated_items(
        self,
        path: str,
        *,
        headers: dict[str, str],
        key: str,
        max_items: int | None = None,
    ) -> list[dict]:
        items: list[dict] = []
        for page in range(1, MAX_PAGES + 1):
            response = self._request(
                "GET",
                path,
                headers=headers,
                params={"per_page": PER_PAGE, "page": page},
            )
            if response.status_code == 404:
                raise NotFoundError("GitHub resource not found.")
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
            if max_items is not None and len(items) >= max_items:
                return items[:max_items]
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

    # --- Workflow run / job retrieval --------------------------------------

    @staticmethod
    def _repository_path(full_name: str) -> str:
        parts = full_name.split("/")
        if (
            len(parts) != 2
            or any(not part or part in (".", "..") for part in parts)
            or any("\\" in part for part in parts)
        ):
            raise UpstreamServiceError("GitHub returned an invalid repository name.")
        return "/".join(quote(part, safe="") for part in parts)

    def list_workflow_runs(
        self, installation_id: int, repository_full_name: str, *, limit: int = 20
    ) -> list[dict[str, Any]]:
        if not 1 <= limit <= PER_PAGE:
            raise ValueError("limit must be between 1 and 100")
        token = self.get_installation_token(installation_id)
        return self._paginated_items(
            f"/repos/{self._repository_path(repository_full_name)}/actions/runs",
            headers=self._token_headers(token),
            key="workflow_runs",
            max_items=limit,
        )

    def list_run_jobs(
        self,
        installation_id: int,
        repository_full_name: str,
        run_id: int,
        *,
        run_attempt: int = 1,
        limit: int = PER_PAGE,
    ) -> list[dict[str, Any]]:
        if run_id <= 0 or run_attempt < 1:
            raise ValueError("run_id and run_attempt must be positive")
        if not 1 <= limit <= PER_PAGE:
            raise ValueError("limit must be between 1 and 100")
        token = self.get_installation_token(installation_id)
        return self._paginated_items(
            f"/repos/{self._repository_path(repository_full_name)}/actions/runs/"
            f"{run_id}/attempts/{run_attempt}/jobs",
            headers=self._token_headers(token),
            key="jobs",
            max_items=limit,
        )

    def download_job_log(
        self,
        installation_id: int,
        repository_full_name: str,
        job_id: int,
        *,
        max_bytes: int,
    ) -> LogDownload:
        """Download a job log without forwarding the token to the redirect host.

        GitHub answers with a 302 to a short-lived object-storage URL. The API
        request carries the installation token; the redirect request is made
        without any Authorization header and the URL is restricted to HTTPS
        (loopback HTTP is allowed for tests).
        """
        if job_id <= 0 or max_bytes <= 0:
            raise ValueError("job_id and max_bytes must be positive")
        token = self.get_installation_token(installation_id)
        api_url = (
            f"{self._base_url}/repos/{self._repository_path(repository_full_name)}"
            f"/actions/jobs/{job_id}/logs"
        )
        result = self._stream_with_retries(
            api_url,
            headers=self._token_headers(token),
            max_bytes=max_bytes,
            allow_redirect=True,
        )
        if result.status_code == 404:
            raise NotFoundError("GitHub job log not found.")
        if result.status_code in (401, 403):
            raise UpstreamServiceError("GitHub rejected the installation token.")
        if result.status_code in (301, 302, 303, 307, 308):
            location = result.location
            if not location:
                raise UpstreamServiceError("GitHub returned an invalid log redirect.")
            safe_location = self._validate_log_redirect(location)
            redirected = self._stream_with_retries(
                safe_location,
                headers={},
                max_bytes=max_bytes,
                allow_redirect=False,
            )
            if redirected.status_code == 404:
                raise UpstreamServiceError("The log artifact is no longer available.")
            if redirected.status_code != 200:
                raise UpstreamServiceError("The log artifact could not be downloaded.")
            return LogDownload(
                content=redirected.content,
                truncated=redirected.truncated,
                content_length=redirected.content_length,
            )
        if result.status_code != 200:
            raise UpstreamServiceError("GitHub returned an unexpected response.")
        return LogDownload(
            content=result.content,
            truncated=result.truncated,
            content_length=result.content_length,
        )

    @staticmethod
    def _validate_log_redirect(location: str) -> str:
        parsed = urlparse(location)
        if parsed.scheme not in ("https", "http"):
            raise UpstreamServiceError("The log redirect used an unsupported scheme.")
        if parsed.username or parsed.password or not parsed.hostname:
            raise UpstreamServiceError("The log redirect was malformed.")
        if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise UpstreamServiceError("The log redirect must use HTTPS.")
        return location

    @contextmanager
    def _stream_response(self, url: str, *, headers: dict[str, str]) -> Iterator[httpx.Response]:
        if self._http is not None:
            with self._http.stream(
                "GET",
                url,
                headers=headers,
                timeout=self._timeout,
                follow_redirects=False,
            ) as response:
                yield response
        else:
            with (
                httpx.Client(timeout=self._timeout) as client,
                client.stream("GET", url, headers=headers, follow_redirects=False) as response,
            ):
                yield response

    @staticmethod
    def _read_limited(response: httpx.Response, max_bytes: int) -> tuple[bytes, bool]:
        chunks: list[bytes] = []
        total = 0
        truncated = False
        for chunk in response.iter_bytes():
            if not chunk:
                continue
            remaining = max_bytes - total
            if len(chunk) > remaining:
                if remaining > 0:
                    chunks.append(chunk[:remaining])
                    total += remaining
                truncated = True
                break
            chunks.append(chunk)
            total += len(chunk)
        return b"".join(chunks), truncated

    @staticmethod
    def _content_length(response: httpx.Response) -> int | None:
        value = response.headers.get("content-length")
        if value is None or not value.isdigit():
            return None
        return int(value)

    def _stream_once(self, url: str, *, headers: dict[str, str], max_bytes: int) -> _StreamResult:
        with self._stream_response(url, headers=headers) as response:
            status = response.status_code
            content_length = self._content_length(response)
            rate_limited = status == 429 or (
                status == 403
                and (
                    response.headers.get("x-ratelimit-remaining") == "0"
                    or "retry-after" in response.headers
                )
            )
            retry_after = self._rate_limit_wait_from_headers(response.headers)
            if status in (301, 302, 303, 307, 308):
                return _StreamResult(
                    status_code=status,
                    location=response.headers.get("location"),
                    content=b"",
                    truncated=False,
                    content_length=content_length,
                    rate_limited=rate_limited,
                    retry_after=retry_after,
                )
            content = b""
            truncated = False
            if status == 200:
                content, truncated = self._read_limited(response, max_bytes)
            return _StreamResult(
                status_code=status,
                location=None,
                content=content,
                truncated=truncated,
                content_length=content_length,
                rate_limited=rate_limited,
                retry_after=retry_after,
            )

    def _stream_with_retries(
        self,
        url: str,
        *,
        headers: dict[str, str],
        max_bytes: int,
        allow_redirect: bool,
    ) -> _StreamResult:
        attempt = 0
        while True:
            try:
                result = self._stream_once(url, headers=headers, max_bytes=max_bytes)
            except httpx.HTTPError as exc:
                if attempt >= self._max_retries:
                    raise UpstreamServiceError("GitHub API could not be reached.") from exc
                self._sleep(self._backoff(attempt))
                attempt += 1
                continue

            if result.rate_limited:
                wait = result.retry_after
                if (
                    wait is None
                    or wait > MAX_RATE_LIMIT_WAIT_SECONDS
                    or attempt >= self._max_retries
                ):
                    raise UpstreamRateLimitError()
                self._sleep(wait)
                attempt += 1
                continue

            if result.status_code >= 500:
                if attempt >= self._max_retries:
                    raise UpstreamServiceError("GitHub API returned a server error.")
                self._sleep(self._backoff(attempt))
                attempt += 1
                continue

            if not allow_redirect and result.status_code in (301, 302, 303, 307, 308):
                raise UpstreamServiceError("GitHub returned an unexpected redirect.")
            return result
