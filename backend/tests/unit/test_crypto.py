"""Unit tests for secret encryption helpers."""

from __future__ import annotations

from app.security.crypto import decrypt_secret, encrypt_secret

KEY = "unit-test-secret-key-with-at-least-32-chars"
OTHER_KEY = "another-unit-test-secret-key-with-32-chars"


def test_roundtrip() -> None:
    ciphertext = encrypt_secret("gho_token_value", secret_key=KEY)
    assert ciphertext != "gho_token_value"
    assert "gho_token_value" not in ciphertext
    assert decrypt_secret(ciphertext, secret_key=KEY) == "gho_token_value"


def test_encryption_is_randomised() -> None:
    assert encrypt_secret("same", secret_key=KEY) != encrypt_secret("same", secret_key=KEY)


def test_wrong_key_returns_none() -> None:
    ciphertext = encrypt_secret("secret", secret_key=KEY)
    assert decrypt_secret(ciphertext, secret_key=OTHER_KEY) is None


def test_tampered_ciphertext_returns_none() -> None:
    ciphertext = encrypt_secret("secret", secret_key=KEY)
    tampered = ciphertext[:-4] + ("AAAA" if not ciphertext.endswith("AAAA") else "BBBB")
    assert decrypt_secret(tampered, secret_key=KEY) is None


def test_empty_values_return_none() -> None:
    assert decrypt_secret(None, secret_key=KEY) is None
    assert decrypt_secret("", secret_key=KEY) is None
