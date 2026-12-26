"""Logging setup.

Local development gets a readable text format; production gets one JSON object
per line so log aggregators can index fields instead of parsing prose.

Structured fields are attached via ``log_event``/``extra=``, merged by the
formatter with a strict allowlist of safe field names, bounded to 512 characters
per value, stripped of control characters and passed through the same
pattern-based secret redaction used for CI logs. Secrets belong in no log line;
redaction is best-effort defence in depth, not a reason to log them.
"""

from __future__ import annotations

import json
import logging
import math
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from app.core.request_context import request_id_var
from app.security.redaction import redact_secrets

_TEXT_FORMAT = "%(asctime)s %(levelname)-8s [%(request_id)s] %(name)s | %(message)s"

MAX_LOG_FIELD_CHARS = 512
MAX_LOG_MESSAGE_CHARS = 2048

_FIELD_KEY = re.compile(r"^[a-z][a-z0-9_.]{0,63}$")
_SENSITIVE_FIELD = re.compile(
    r"(token|secret|password|passwd|authorization|cookie|credential|"
    r"api[_-]?key|private[_-]?key|session)",
    re.IGNORECASE,
)
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
_RESERVED_RECORD_KEYS = frozenset(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "request_id",
    "environment",
    "timestamp",
    "level",
    "logger",
    "exception",
}


def redact_log_text(text: str) -> str:
    """Redact recognised credential shapes from log text."""
    redacted, _count = redact_secrets(text)
    return redacted


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)] + "..."


MAX_LOG_COLLECTION_ITEMS = 20
MAX_LOG_NESTING_DEPTH = 3


def _sanitize_scalar(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    text = "" if value is None else str(value)
    text = redact_log_text(text)
    text = _CONTROL_CHARACTERS.sub(" ", text)
    return _truncate(text, MAX_LOG_FIELD_CHARS)


def _sanitize_value(value: Any, depth: int) -> Any:
    if depth > MAX_LOG_NESTING_DEPTH:
        return "[TRUNCATED]"
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= MAX_LOG_COLLECTION_ITEMS:
                sanitized["_truncated"] = True
                break
            if not isinstance(key, str) or not _FIELD_KEY.fullmatch(key):
                continue
            if _SENSITIVE_FIELD.search(key):
                sanitized[key] = "[REDACTED]"
                continue
            sanitized[key] = _sanitize_value(item, depth + 1)
        return sanitized
    if isinstance(value, (list, tuple)):
        items = list(value)
        sanitized_items = [
            _sanitize_value(item, depth + 1) for item in items[:MAX_LOG_COLLECTION_ITEMS]
        ]
        if len(items) > MAX_LOG_COLLECTION_ITEMS:
            sanitized_items.append("[TRUNCATED]")
        return sanitized_items
    return _sanitize_scalar(value)


def sanitize_log_value(value: Any) -> Any:
    """Return a bounded, redacted value suitable for JSON logs.

    Scalars become single-line strings/numbers; mappings and sequences are
    sanitised recursively with bounded depth/size and sensitive keys redacted.
    """
    return _sanitize_value(value, 0)


def sanitize_log_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """Keep only safe, lower-case field names and redact sensitive values."""
    sanitized: dict[str, Any] = {}
    for key, value in fields.items():
        if not isinstance(key, str) or not _FIELD_KEY.fullmatch(key):
            continue
        if _SENSITIVE_FIELD.search(key):
            sanitized[key] = "[REDACTED]"
            continue
        sanitized[key] = _sanitize_value(value, 0)
    return sanitized


class RequestIdFilter(logging.Filter):
    """Copy the current request id onto every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get() or "-"
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _truncate(redact_log_text(record.getMessage()), MAX_LOG_MESSAGE_CHARS),
        }
        if record.exc_info:
            payload["exception"] = redact_log_text(self.formatException(record.exc_info))
        if "request_id" in record.__dict__:
            payload["request_id"] = sanitize_log_value(record.__dict__["request_id"])
        if "environment" in record.__dict__:
            payload["environment"] = sanitize_log_value(record.__dict__["environment"])
        extras = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _RESERVED_RECORD_KEYS and not key.startswith("_")
        }
        payload.update(sanitize_log_fields(extras))
        return json.dumps(payload, default=str)


class RedactingTextFormatter(logging.Formatter):
    """Human-readable local formatter that still redacts secret shapes."""

    def format(self, record: logging.LogRecord) -> str:
        return _truncate(redact_log_text(super().format(record)), MAX_LOG_MESSAGE_CHARS)


def log_event(logger: logging.Logger, level: int, event: str, **fields: Any) -> None:
    """Emit a structured log event with safe, bounded extra fields.

    ``event`` is both the message and the structured ``event`` field; the
    formatter applies redaction/bounds again so even accidental secret-shaped
    values never become unbounded multi-line log output.
    """
    logger.log(level, event, extra={"event": event, **fields})


def configure_logging(level: str = "INFO", *, json_output: bool = False) -> None:
    """Install a single stdout handler on the root logger.

    Idempotent: calling it twice (uvicorn reload, tests) does not duplicate
    handlers.
    """
    root = logging.getLogger()
    if getattr(root, "_cifi_configured", False):
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if json_output else RedactingTextFormatter(_TEXT_FORMAT))
    handler.addFilter(RequestIdFilter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    root._cifi_configured = True  # type: ignore[attr-defined]
