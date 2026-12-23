"""Stateless CSRF token derivation for cookie-authenticated sessions.

The session cookie is ``HttpOnly``; the CSRF token is a keyed HMAC of the raw
session token and is only delivered in the ``X-CSRF-Token`` response header of
an authenticated ``GET /api/v1/auth/csrf`` request. The browser keeps it in
memory (never ``localStorage``) and echoes it in the ``X-CSRF-Token`` request
header on state-changing requests. A cross-site attacker can neither read the
header (same-origin policy) nor forge the value without ``SECRET_KEY``.
"""

from __future__ import annotations

import hashlib
import hmac


def derive_csrf_token(raw_session_token: str, *, secret_key: str) -> str:
    """Return the hex CSRF token bound to a raw session cookie value."""
    return hmac.new(
        secret_key.encode("utf-8"),
        b"csrf:" + raw_session_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def csrf_tokens_match(expected: str, supplied: str) -> bool:
    """Constant-time comparison of two CSRF token strings."""
    return hmac.compare_digest(expected.encode("utf-8"), supplied.encode("utf-8"))
