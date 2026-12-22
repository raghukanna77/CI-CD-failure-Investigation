"""Unit tests for the GitHub OAuth client using an in-memory transport."""

from __future__ import annotations

import httpx
import pytest

from app.core.exceptions import UpstreamServiceError
from app.integrations.github_oauth import GitHubOAuthClient


def _client(handler) -> GitHubOAuthClient:
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return GitHubOAuthClient(
        client_id="cid",
        client_secret="csecret",
        redirect_uri="http://localhost:8000/api/v1/auth/github/callback",
        http_client=http,
    )


def test_build_authorize_url_contains_expected_parameters() -> None:
    url = _client(lambda request: httpx.Response(500)).build_authorize_url("state-123")
    assert url.startswith("https://github.com/login/oauth/authorize?")
    assert "client_id=cid" in url
    assert "state=state-123" in url
    assert "scope=read%3Auser+user%3Aemail" in url
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A8000" in url


def test_exchange_code_posts_secret_server_side() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"access_token": "gho_token"})

    token = _client(handler).exchange_code("code-1")

    assert token == "gho_token"
    assert len(seen) == 1
    assert seen[0].url == httpx.URL("https://github.com/login/oauth/access_token")
    assert b"client_secret=csecret" in seen[0].content
    assert b"code=code-1" in seen[0].content


def test_exchange_code_rejects_error_payload() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "bad_verification_code"})

    with pytest.raises(UpstreamServiceError):
        _client(handler).exchange_code("bad")


def test_exchange_code_rejects_non_200() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="oops")

    with pytest.raises(UpstreamServiceError):
        _client(handler).exchange_code("code")


def test_fetch_profile_uses_public_email_when_present() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/user"
        assert request.headers["authorization"] == "Bearer gho_token"
        return httpx.Response(
            200,
            json={
                "id": 7,
                "login": "octocat",
                "name": "Octo",
                "email": "octo@example.com",
                "avatar_url": "https://example/avatar.png",
            },
        )

    profile = _client(handler).fetch_profile("gho_token")
    assert profile.id == 7
    assert profile.email == "octo@example.com"


def test_fetch_profile_falls_back_to_primary_verified_email() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user":
            return httpx.Response(200, json={"id": 7, "login": "octocat", "email": None})
        assert request.url.path == "/user/emails"
        return httpx.Response(
            200,
            json=[
                {"email": "unverified@example.com", "primary": True, "verified": False},
                {"email": "secondary@example.com", "primary": False, "verified": True},
                {"email": "primary@example.com", "primary": True, "verified": True},
            ],
        )

    profile = _client(handler).fetch_profile("gho_token")
    assert profile.email == "primary@example.com"


def test_fetch_profile_tolerates_email_endpoint_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user":
            return httpx.Response(200, json={"id": 7, "login": "octocat", "email": None})
        return httpx.Response(500, text="boom")

    profile = _client(handler).fetch_profile("gho_token")
    assert profile.email is None


def test_fetch_profile_rejects_malformed_payload() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"login": "octocat"})

    with pytest.raises(UpstreamServiceError):
        _client(handler).fetch_profile("gho_token")


def test_network_errors_are_mapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(UpstreamServiceError):
        _client(handler).exchange_code("code")
