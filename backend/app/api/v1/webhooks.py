"""GitHub webhook receiver.

Order of checks is deliberate:

1. Secret configured? Fail closed with 503 if not.
2. Body size bounded.
3. HMAC-SHA256 signature over the exact raw bytes, compared in constant time.
4. Content type, delivery/event headers and JSON shape validated.
5. Delivery recorded and handled idempotently by ``X-GitHub-Delivery``.

No request field is trusted before step 3 succeeds, and no signature/secret
value is ever logged or echoed.
"""

from __future__ import annotations

import json
import re
from typing import Any, NoReturn

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.deps import DbSession, SettingsDep, TaskDispatcherDep
from app.core.exceptions import (
    BadRequestError,
    InvalidSignatureError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    WebhookNotConfiguredError,
)
from app.models.enums import WebhookStatus
from app.security.webhooks import verify_signature
from app.services.investigation_jobs import (
    mark_dispatch_failed,
    publish_investigation_tasks,
)
from app.services.webhooks import process_webhook_delivery

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

DELIVERY_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,64}")
EVENT_TYPE_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,63}")


def _reject_json_constant(value: str) -> NoReturn:
    # Python's json module accepts NaN/Infinity by default, which PostgreSQL
    # JSONB rejects. Reject them up front as invalid JSON.
    raise ValueError(f"Unsupported JSON constant: {value}")


@router.post(
    "/github",
    status_code=202,
    summary="Receive GitHub App webhook events",
    description=(
        "Requires `X-Hub-Signature-256` (HMAC-SHA256 over the exact raw body), "
        "`X-GitHub-Delivery` and `X-GitHub-Event`, with `Content-Type: "
        "application/json`. Duplicate delivery IDs return `200` with "
        "`status: duplicate`; new deliveries return `202` with status "
        "`processed`, "
        "`ignored` or `failed`. Fails closed with `503 webhook_not_configured` "
        "when `GITHUB_WEBHOOK_SECRET` is unset."
    ),
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"type": "object"}}},
        }
    },
)
async def github_webhook(
    request: Request,
    db: DbSession,
    settings: SettingsDep,
    dispatcher: TaskDispatcherDep,
) -> JSONResponse:
    secret = settings.github_webhook_secret
    if secret is None or not secret.get_secret_value():
        raise WebhookNotConfiguredError()
    secret_value = secret.get_secret_value()

    content_length = request.headers.get("content-length")
    if (
        content_length is not None
        and content_length.isdigit()
        and int(content_length) > settings.webhook_max_body_bytes
    ):
        raise PayloadTooLargeError()

    raw_body = await request.body()
    if len(raw_body) > settings.webhook_max_body_bytes:
        raise PayloadTooLargeError()

    if not verify_signature(secret_value, raw_body, request.headers.get("x-hub-signature-256")):
        raise InvalidSignatureError()

    content_type = request.headers.get("content-type", "").lower()
    if not content_type.startswith("application/json"):
        raise UnsupportedMediaTypeError("Webhook payloads must use application/json.")

    delivery_id = request.headers.get("x-github-delivery", "").strip()
    if not DELIVERY_ID_PATTERN.fullmatch(delivery_id):
        raise BadRequestError("Missing or invalid X-GitHub-Delivery header.")
    event_type = request.headers.get("x-github-event", "").strip()
    if not EVENT_TYPE_PATTERN.fullmatch(event_type):
        raise BadRequestError("Missing or invalid X-GitHub-Event header.")

    try:
        payload: Any = json.loads(raw_body, parse_constant=_reject_json_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise BadRequestError("Webhook payload is not valid JSON.") from None
    if not isinstance(payload, dict):
        raise BadRequestError("Webhook payload must be a JSON object.")

    outcome = process_webhook_delivery(
        db,
        event_type=event_type,
        delivery_id=delivery_id,
        payload=payload,
        settings=settings,
    )
    if outcome.pending_tasks:
        if dispatcher is None:
            for task in outcome.pending_tasks:
                if mark_dispatch_failed(db, run_id=task.run_id, task_id=task.task_id):
                    db.commit()
        else:
            publish_investigation_tasks(db, dispatcher, outcome.pending_tasks)
    delivery = outcome.delivery
    if delivery is None:
        return JSONResponse(status_code=200, content={"status": "duplicate"})
    if delivery.status is WebhookStatus.FAILED:
        return JSONResponse(status_code=202, content={"status": "failed"})
    if delivery.status is WebhookStatus.IGNORED:
        return JSONResponse(status_code=202, content={"status": "ignored"})
    return JSONResponse(status_code=202, content={"status": "processed"})
