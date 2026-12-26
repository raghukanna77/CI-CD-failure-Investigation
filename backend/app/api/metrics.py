"""Prometheus metrics endpoint.

Mounted at the application root (like health probes) because it is an
operational contract for scrapers, not a product API. Access is controlled by
configuration:

* ``METRICS_ENABLED=false`` -> ``404 not_found``.
* Production defaults to disabled; enabling it requires
  ``METRICS_BEARER_TOKEN`` (validated at startup).
* When a bearer token is configured, every request must present
  ``Authorization: Bearer <token>`` (constant-time comparison). The token is
  never logged. Restrict this endpoint at the ingress/network layer as well.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from app.core.config import Settings
from app.core.dependencies import get_app_settings
from app.core.exceptions import NotFoundError
from app.core.metrics import METRICS, PROMETHEUS_CONTENT_TYPE
from app.schemas.health import ErrorResponse

router = APIRouter(tags=["health"])

SettingsDep = Annotated[Settings, Depends(get_app_settings)]

_UNAUTHORIZED_BODY = {
    "error": {"code": "unauthenticated", "message": "Authentication is required."}
}


def _authorized(header_value: str | None, token: str) -> bool:
    if not header_value:
        return False
    scheme, _, supplied = header_value.partition(" ")
    if scheme.lower() != "bearer":
        return False
    supplied = supplied.strip()
    if not supplied:
        return False
    # Compare fixed-length digests so the comparison does not leak token length.
    supplied_digest = hashlib.sha256(supplied.encode("utf-8")).digest()
    expected_digest = hashlib.sha256(token.encode("utf-8")).digest()
    return hmac.compare_digest(supplied_digest, expected_digest)


@router.get(
    "/metrics",
    response_class=PlainTextResponse,
    summary="Prometheus metrics",
    description=(
        "Exposes per-process operational metrics in Prometheus text exposition "
        "format. Disabled in production unless explicitly configured with a "
        "bearer token; never exposes tenant ids, request bodies, logs or secrets."
    ),
    responses={
        200: {
            "description": "Prometheus text exposition",
            "content": {
                "text/plain": {
                    "schema": {"type": "string"},
                    "example": "# HELP cifi_http_requests_total Total HTTP requests...\n",
                }
            },
        },
        401: {
            "model": ErrorResponse,
            "description": "Missing or invalid bearer token",
        },
        404: {
            "model": ErrorResponse,
            "description": "Metrics endpoint disabled",
        },
    },
)
def metrics(
    request: Request,
    settings: SettingsDep,
) -> Response:
    if not settings.metrics_enabled_resolved:
        raise NotFoundError("Metrics are not enabled.")

    expected_token = settings.metrics_bearer_token_value
    if expected_token is not None and not _authorized(
        request.headers.get("authorization"), expected_token
    ):
        return JSONResponse(
            status_code=401,
            content=_UNAUTHORIZED_BODY,
            headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
        )

    return Response(
        content=METRICS.render(),
        media_type=PROMETHEUS_CONTENT_TYPE,
        headers={"Cache-Control": "no-store"},
    )
