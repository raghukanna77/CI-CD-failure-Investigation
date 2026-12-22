"""Logging setup.

Local development gets a readable text format; production gets one JSON object
per line so log aggregators can index fields instead of parsing prose.

Deliberately dependency-free: a ~40 line formatter is enough for Phase 1, and
avoids adding structlog before we need its context-binding features.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.request_context import request_id_var

_TEXT_FORMAT = "%(asctime)s %(levelname)-8s [%(request_id)s] %(name)s | %(message)s"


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
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        # Allow callers to attach structured fields via logger.info(..., extra={...}).
        for key in ("request_id", "environment"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO", *, json_output: bool = False) -> None:
    """Install a single stdout handler on the root logger.

    Idempotent: calling it twice (uvicorn reload, tests) does not duplicate
    handlers.
    """
    root = logging.getLogger()
    if getattr(root, "_cifi_configured", False):
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if json_output else logging.Formatter(_TEXT_FORMAT))
    handler.addFilter(RequestIdFilter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    root._cifi_configured = True  # type: ignore[attr-defined]
