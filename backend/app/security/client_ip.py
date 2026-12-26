"""Client IP resolution for rate limiting and audit attribution.

``X-Forwarded-For`` is trivially spoofed by clients, so it is only consulted
when the deployment explicitly declares how many trusted reverse proxies sit in
front of the API (``RATE_LIMIT_TRUSTED_PROXY_HOPS``). With ``N`` trusted hops,
the client address is the ``N``-th entry from the right of the header: each
proxy appends the address of the peer that connected to it, so entries to the
left of that position are client-controlled.

Only syntactically valid IP addresses are accepted from the header; anything
else falls back to the socket peer. Non-IP peers (for example ``testclient``
under Starlette's TestClient) are kept as a short sanitised label so local
tests and audit rows still have an attribution value.
"""

from __future__ import annotations

from ipaddress import ip_address

from starlette.datastructures import Headers
from starlette.types import Scope


def _normalise_ip(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    try:
        return str(ip_address(candidate))
    except ValueError:
        return None


def _sanitise_peer_label(value: str) -> str | None:
    cleaned = "".join(ch for ch in value if ch.isprintable() and not ch.isspace())
    return cleaned[:45] or None


def resolve_client_ip(
    *,
    peer_host: str | None,
    forwarded_for: str | None,
    trusted_proxy_hops: int,
) -> str | None:
    """Return the attributed client IP without trusting spoofable headers."""
    if trusted_proxy_hops > 0 and forwarded_for:
        entries = [entry.strip() for entry in forwarded_for.split(",") if entry.strip()]
        if len(entries) >= trusted_proxy_hops:
            candidate = _normalise_ip(entries[-trusted_proxy_hops])
            if candidate is not None:
                return candidate
    if peer_host:
        normalised = _normalise_ip(peer_host)
        if normalised is not None:
            return normalised
        return _sanitise_peer_label(peer_host)
    return None


def resolve_client_ip_from_scope(scope: Scope, *, trusted_proxy_hops: int) -> str | None:
    """Resolve the client IP from an ASGI HTTP scope."""
    client = scope.get("client")
    peer_host = client[0] if client else None
    headers = Headers(scope=scope)
    return resolve_client_ip(
        peer_host=peer_host,
        forwarded_for=headers.get("x-forwarded-for"),
        trusted_proxy_hops=trusted_proxy_hops,
    )
