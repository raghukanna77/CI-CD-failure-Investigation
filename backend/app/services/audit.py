"""Append-only audit trail helpers for security-relevant actions.

Rows are added to the caller's SQLAlchemy session so the audit record commits
atomically with the state change it describes. Contexts are intentionally
explicit, bounded and sanitised: callers must only pass identifiers, enums and
booleans, never raw CI logs, session cookies, OAuth tokens or secrets.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.audit import AuditLog
from app.security.client_ip import resolve_client_ip

MAX_USER_AGENT_LENGTH = 512
MAX_IP_LENGTH = 45
MAX_RESOURCE_ID_LENGTH = 64
MAX_ACTION_LENGTH = 128
MAX_CONTEXT_BYTES = 4096


def _clean_text(value: str | None, max_length: int) -> str | None:
    if not value:
        return None
    cleaned = "".join(
        ch for ch in value if ch.isprintable() and ch not in {"\r", "\n", "\t"}
    ).strip()
    if not cleaned:
        return None
    return cleaned[:max_length]


def _sanitise_context(value: Any, *, depth: int = 0) -> Any:
    if depth > 4:
        return "[truncated]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, str):
        return value[:256]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in list(value.items())[:32]:
            if isinstance(key, str) and key:
                result[key[:64]] = _sanitise_context(item, depth=depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [_sanitise_context(item, depth=depth + 1) for item in list(value)[:50]]
    return "[unsupported]"


def _bounded_context(context: dict[str, Any] | None) -> dict[str, Any] | None:
    if context is None:
        return None
    sanitised = _sanitise_context(context)
    if not isinstance(sanitised, dict):
        return None
    encoded = json.dumps(sanitised, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(encoded.encode("utf-8")) > MAX_CONTEXT_BYTES:
        return {"truncated": True}
    return sanitised


def record_audit(
    db: Session,
    *,
    action: str,
    organization_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | int | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    context: dict[str, Any] | None = None,
) -> AuditLog:
    """Stage an audit row in the current transaction (caller commits)."""
    if not action or len(action) > MAX_ACTION_LENGTH:
        raise ValueError("Invalid audit action")
    row = AuditLog(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type[:64] if resource_type else None,
        resource_id=(
            str(resource_id)[:MAX_RESOURCE_ID_LENGTH] if resource_id is not None else None
        ),
        ip_address=_clean_text(ip_address, MAX_IP_LENGTH),
        user_agent=_clean_text(user_agent, MAX_USER_AGENT_LENGTH),
        context=_bounded_context(context),
    )
    db.add(row)
    return row


def request_audit_metadata(request: Request, settings: Settings) -> tuple[str | None, str | None]:
    """Return sanitised ``(ip_address, user_agent)`` for the request."""
    client_ip = resolve_client_ip(
        peer_host=request.client.host if request.client else None,
        forwarded_for=request.headers.get("x-forwarded-for"),
        trusted_proxy_hops=settings.rate_limit_trusted_proxy_hops,
    )
    user_agent = _clean_text(request.headers.get("user-agent"), MAX_USER_AGENT_LENGTH)
    return client_ip, user_agent
