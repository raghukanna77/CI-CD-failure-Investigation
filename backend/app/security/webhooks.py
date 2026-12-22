"""GitHub webhook signature primitives.

GitHub signs the raw request body with HMAC-SHA256 using the webhook secret and
sends ``X-Hub-Signature-256: sha256=<hex>``. Verification must run on the exact
raw bytes, before any JSON parsing or re-serialisation.
"""

from __future__ import annotations

import hashlib
import hmac

SIGNATURE_PREFIX = "sha256="
MAX_SIGNATURE_HEADER_LENGTH = 128


def compute_signature(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}"


def verify_signature(secret: str, body: bytes, signature_header: str | None) -> bool:
    if not secret or not signature_header:
        return False
    if len(signature_header) > MAX_SIGNATURE_HEADER_LENGTH:
        return False
    if not signature_header.startswith(SIGNATURE_PREFIX):
        return False
    expected = compute_signature(secret, body)
    # Compare as bytes so a non-ASCII header value cannot raise TypeError.
    return hmac.compare_digest(expected.encode("utf-8"), signature_header.encode("utf-8"))
