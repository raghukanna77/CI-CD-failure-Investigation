"""Request-scoped context shared between middleware and logging.

A ``ContextVar`` is used instead of passing the request id through every
function: it is async-safe (each request task gets its own value) and logging
filters can read it without touching business code.
"""

from __future__ import annotations

from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    return request_id_var.get()
