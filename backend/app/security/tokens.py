"""Opaque token generation, hashing and constant-time comparison."""

from __future__ import annotations

import hashlib
import hmac
import secrets

TOKEN_BYTES = 32


def generate_token(nbytes: int = TOKEN_BYTES) -> str:
    """Return a URL-safe random token (~43 chars for 32 bytes)."""
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """SHA-256 hex digest used as the database lookup key.

    The raw token is high-entropy random data, so a fast hash is appropriate:
    brute force is infeasible and lookup stays index-friendly. Passwords would
    need a slow KDF instead (this project uses GitHub OAuth, no passwords).
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def tokens_match(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))
