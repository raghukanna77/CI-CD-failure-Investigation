"""Unit tests for webhook signature verification."""

from __future__ import annotations

from app.security.webhooks import compute_signature, verify_signature

SECRET = "unit-test-webhook-secret"
BODY = b'{"action":"completed"}'


def test_valid_signature_verifies() -> None:
    signature = compute_signature(SECRET, BODY)
    assert signature.startswith("sha256=")
    assert verify_signature(SECRET, BODY, signature) is True


def test_signature_is_bound_to_exact_body() -> None:
    signature = compute_signature(SECRET, BODY)
    assert verify_signature(SECRET, BODY + b" ", signature) is False


def test_wrong_secret_fails() -> None:
    signature = compute_signature(SECRET, BODY)
    assert verify_signature("other-secret", BODY, signature) is False


def test_missing_or_malformed_header_fails() -> None:
    signature = compute_signature(SECRET, BODY)
    assert verify_signature(SECRET, BODY, None) is False
    assert verify_signature(SECRET, BODY, "") is False
    assert verify_signature(SECRET, BODY, signature.removeprefix("sha256=")) is False
    assert verify_signature(SECRET, BODY, "sha1=deadbeef") is False


def test_non_ascii_header_does_not_raise() -> None:
    assert verify_signature(SECRET, BODY, "sha256=\u00e9\u00e9\u00e9") is False


def test_oversized_header_is_rejected() -> None:
    assert verify_signature(SECRET, BODY, "sha256=" + "a" * 500) is False


def test_empty_secret_never_verifies() -> None:
    signature = compute_signature("", BODY)
    assert verify_signature("", BODY, signature) is False
