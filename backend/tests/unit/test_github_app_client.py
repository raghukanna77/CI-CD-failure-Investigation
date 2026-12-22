"""Unit tests for the GitHub App client using an in-memory HTTP transport."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.exceptions import (
    NotFoundError,
    UpstreamRateLimitError,
    UpstreamServiceError,
)
from app.integrations.github_app import GitHubAppClient, build_app_jwt

APP_ID = 123456
BASE_URL = "https://api.github.com"


@pytest.fixture(scope="module")
def rsa_keys() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )
    return private_pem, public_pem


class Harness:
    def __init__(self, handler) -> None:
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []
        self.now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

        def wrapped(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request, self)

        self._transport = httpx.MockTransport(wrapped)
        self._http = httpx.Client(transport=self._transport)

    def client(self, private_pem: str, *, max_retries: int = 3) -> GitHubAppClient:
        return GitHubAppClient(
            app_id=APP_ID,
            private_key_pem=private_pem,
            base_url=BASE_URL,
            http_client=self._http,
            max_retries=max_retries,
            timeout_seconds=5.0,
            refresh_margin_seconds=300,
            sleep=self.sleeps.append,
            clock=lambda: self.now,
        )


def _json(status: int, payload: dict, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(
        status,
        content=json.dumps(payload).encode(),
        headers={"content-type": "application/json", **(headers or {})},
    )


def _repo_payload(index: int) -> dict:
    return {
        "id": index,
        "name": f"repo-{index}",
        "full_name": f"acme/repo-{index}",
        "owner": {"login": "acme"},
        "default_branch": "main",
        "language": "Python",
        "private": True,
        "archived": False,
    }


def test_app_jwt_is_rs256_signed_with_expected_claims(rsa_keys: tuple[str, str]) -> None:
    private_pem, public_pem = rsa_keys
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    token = build_app_jwt(APP_ID, private_pem, now=now)
    header = jwt.get_unverified_header(token)
    claims = jwt.decode(
        token,
        public_pem,
        algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False},
    )

    assert header["alg"] == "RS256"
    assert claims["iss"] == str(APP_ID)
    assert claims["exp"] - claims["iat"] == 600
    assert claims["iat"] <= int(now.timestamp())


def test_installation_token_is_cached_until_refresh_margin(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys
    calls = {"tokens": 0}

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/access_tokens"):
            calls["tokens"] += 1
            return _json(
                201,
                {
                    "token": f"ghs_{calls['tokens']}",
                    "expires_at": (harness.now + timedelta(hours=1))
                    .isoformat()
                    .replace("+00:00", "Z"),
                },
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    harness = Harness(handler)
    client = harness.client(private_pem)

    assert client.get_installation_token(42) == "ghs_1"
    assert client.get_installation_token(42) == "ghs_1"
    assert calls["tokens"] == 1

    # Advance to within the 5-minute refresh margin: a new token is minted.
    harness.now += timedelta(minutes=56)
    assert client.get_installation_token(42) == "ghs_2"
    assert calls["tokens"] == 2

    client.invalidate_token(42)
    assert client.get_installation_token(42) == "ghs_3"


def test_token_request_uses_app_jwt_authorization_header(rsa_keys: tuple[str, str]) -> None:
    private_pem, public_pem = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        return _json(
            201,
            {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"},
        )

    harness = Harness(handler)
    client = harness.client(private_pem)
    client.get_installation_token(7)

    authorization = harness.requests[0].headers["authorization"]
    assert authorization.startswith("Bearer ")
    token = authorization.removeprefix("Bearer ")
    claims = jwt.decode(
        token,
        public_pem,
        algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False},
    )
    assert claims["iss"] == str(APP_ID)
    assert harness.requests[0].url.path == "/app/installations/7/access_tokens"


def test_repository_listing_paginates(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"})
        page = int(request.url.params.get("page", "1"))
        assert request.url.params.get("per_page") == "100"
        if page == 1:
            return _json(
                200,
                {"total_count": 101, "repositories": [_repo_payload(i) for i in range(100)]},
            )
        return _json(
            200,
            {"total_count": 101, "repositories": [_repo_payload(100)]},
        )

    harness = Harness(handler)
    repos = harness.client(private_pem).list_installation_repositories(42)

    assert len(repos) == 101
    assert repos[0].full_name == "acme/repo-0"
    assert repos[0].owner_login == "acme"
    assert repos[-1].github_repository_id == 100
    list_requests = [r for r in harness.requests if r.method == "GET"]
    assert len(list_requests) == 2


def test_server_error_is_retried_with_backoff_then_succeeds(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys
    attempts = {"count": 0}

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] < 3:
            return httpx.Response(502, text="bad gateway")
        return _json(
            200,
            {
                "id": 42,
                "account": {"login": "acme", "type": "Organization"},
                "suspended_at": None,
            },
        )

    harness = Harness(handler)
    info = harness.client(private_pem).get_installation(42)

    assert info.account_login == "acme"
    assert attempts["count"] == 3
    assert harness.sleeps == [0.5, 1.0]


def test_retries_are_bounded(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        return httpx.Response(500, text="boom")

    harness = Harness(handler)
    with pytest.raises(UpstreamServiceError):
        harness.client(private_pem, max_retries=2).get_installation(42)

    assert len(harness.requests) == 3
    assert harness.sleeps == [0.5, 1.0]


def test_network_errors_are_retried_then_mapped(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    harness = Harness(handler)
    with pytest.raises(UpstreamServiceError):
        harness.client(private_pem, max_retries=1).get_installation(42)
    assert len(harness.requests) == 2


def test_long_rate_limit_fails_fast_without_sleeping(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        return httpx.Response(
            403,
            json={"message": "rate limit"},
            headers={
                "x-ratelimit-remaining": "0",
                "x-ratelimit-reset": str(int(harness.now.timestamp()) + 3600),
            },
        )

    harness = Harness(handler)
    with pytest.raises(UpstreamRateLimitError):
        harness.client(private_pem).get_installation(42)

    assert len(harness.requests) == 1
    assert harness.sleeps == []


def test_short_rate_limit_waits_and_retries(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys
    attempts = {"count": 0}

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, headers={"retry-after": "2"})
        return _json(
            200,
            {
                "id": 42,
                "account": {"login": "acme", "type": "User"},
                "suspended_at": None,
            },
        )

    harness = Harness(handler)
    info = harness.client(private_pem).get_installation(42)

    assert info.account_type == "User"
    assert harness.sleeps == [2.0]


def test_not_found_and_auth_failures_are_mapped(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def not_found(request: httpx.Request, harness: Harness) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    with pytest.raises(NotFoundError):
        Harness(not_found).client(private_pem).get_installation(42)

    def unauthorized(request: httpx.Request, harness: Harness) -> httpx.Response:
        return httpx.Response(401, json={"message": "Bad credentials"})

    with pytest.raises(UpstreamServiceError):
        Harness(unauthorized).client(private_pem).create_installation_token(42)


def test_non_json_response_is_mapped(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        return httpx.Response(201, text="not json")

    with pytest.raises(UpstreamServiceError):
        Harness(handler).client(private_pem).create_installation_token(42)


def test_malformed_token_payload_is_rejected(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        return _json(201, {"expires_at": "2026-01-01T13:00:00Z"})

    with pytest.raises(UpstreamServiceError):
        Harness(handler).client(private_pem).create_installation_token(42)


def test_list_user_installations_returns_ids(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        assert request.url.path == "/user/installations"
        assert request.headers["authorization"] == "Bearer gho_user"
        return _json(
            200,
            {"total_count": 2, "installations": [{"id": 5}, {"id": 9}]},
        )

    harness = Harness(handler)
    assert harness.client(private_pem).list_user_installations("gho_user") == {5, 9}


def test_suspended_at_is_parsed(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        return _json(
            200,
            {
                "id": 42,
                "account": {"login": "acme", "type": "Organization"},
                "suspended_at": "2026-01-01T10:00:00Z",
            },
        )

    info = Harness(handler).client(private_pem).get_installation(42)
    assert info.suspended_at == datetime(2026, 1, 1, 10, 0, tzinfo=UTC)


def test_workflow_runs_are_listed_with_token_and_limit(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"})
        assert request.url.path == "/repos/acme/api/actions/runs"
        assert request.headers["authorization"] == "Bearer ghs_x"
        assert request.url.params["page"] == "1"
        return _json(
            200,
            {
                "total_count": 2,
                "workflow_runs": [{"id": 1, "name": "CI"}, {"id": 2, "name": "CI"}],
            },
        )

    harness = Harness(handler)
    runs = harness.client(private_pem).list_workflow_runs(42, "acme/api", limit=2)

    assert [run["id"] for run in runs] == [1, 2]


def test_workflow_runs_limit_is_bounded(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys
    harness = Harness(lambda request, harness: _json(200, {"workflow_runs": []}))

    with pytest.raises(ValueError):
        harness.client(private_pem).list_workflow_runs(42, "acme/api", limit=101)


def test_workflow_runs_404_is_not_found(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"})
        return httpx.Response(404, json={"message": "Not Found"})

    with pytest.raises(NotFoundError):
        Harness(handler).client(private_pem).list_workflow_runs(42, "acme/missing")


def test_run_jobs_use_attempt_endpoint_and_limit(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"})
        assert request.url.path == "/repos/acme/api/actions/runs/77/attempts/2/jobs"
        return _json(
            200,
            {"total_count": 2, "jobs": [{"id": 10}, {"id": 11}]},
        )

    harness = Harness(handler)
    jobs = harness.client(private_pem).list_run_jobs(42, "acme/api", 77, run_attempt=2, limit=1)

    assert [job["id"] for job in jobs] == [10]


def test_job_log_follows_redirect_without_forwarding_token(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_secret", "expires_at": "2026-01-01T13:00:00Z"})
        if request.url.host == "api.github.com":
            assert request.headers["authorization"] == "Bearer ghs_secret"
            return httpx.Response(302, headers={"location": "https://objects.example/logs/job-9"})
        assert request.url.host == "objects.example"
        assert "authorization" not in request.headers
        return httpx.Response(200, content=b"line one\nline two\n")

    harness = Harness(handler)
    result = harness.client(private_pem).download_job_log(42, "acme/api", 9, max_bytes=1024)

    assert result.content == b"line one\nline two\n"
    assert result.truncated is False
    assert len(harness.requests) == 3


def test_job_log_is_truncated_at_limit(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"})
        if request.url.host == "api.github.com":
            return httpx.Response(302, headers={"location": "https://objects.example/logs/job-9"})
        return httpx.Response(200, content=b"a" * 100)

    result = Harness(handler).client(private_pem).download_job_log(42, "acme/api", 9, max_bytes=10)

    assert result.content == b"a" * 10
    assert result.truncated is True


def test_job_log_rejects_non_https_redirect(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"})
        return httpx.Response(302, headers={"location": "http://evil.example/log"})

    with pytest.raises(UpstreamServiceError):
        Harness(handler).client(private_pem).download_job_log(42, "acme/api", 9, max_bytes=1024)


def test_job_log_404_is_not_found(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"})
        return httpx.Response(404, json={"message": "Not Found"})

    with pytest.raises(NotFoundError):
        Harness(handler).client(private_pem).download_job_log(42, "acme/api", 9, max_bytes=1024)


def test_job_log_server_error_is_retried(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys
    attempts = {"count": 0}

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"})
        if request.url.host == "objects.example":
            return httpx.Response(200, content=b"ok")
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(500, text="boom")
        return httpx.Response(302, headers={"location": "https://objects.example/log"})

    harness = Harness(handler)
    result = harness.client(private_pem).download_job_log(42, "acme/api", 9, max_bytes=1024)

    assert result.content == b"ok"
    assert harness.sleeps == [0.5]


def test_invalid_repository_name_is_rejected(rsa_keys: tuple[str, str]) -> None:
    private_pem, _ = rsa_keys

    def handler(request: httpx.Request, harness: Harness) -> httpx.Response:
        if request.method == "POST":
            return _json(201, {"token": "ghs_x", "expires_at": "2026-01-01T13:00:00Z"})
        raise AssertionError("should not call GitHub")

    with pytest.raises(UpstreamServiceError):
        Harness(handler).client(private_pem).list_workflow_runs(42, "bad/name/extra")
