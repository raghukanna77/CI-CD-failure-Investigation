"""Request-scoped context shared between middleware, tasks and logging.

A ``ContextVar`` is used instead of passing the request id through every
function: it is async-safe (each request task gets its own value) and logging
filters can read it without touching business code. Celery task wrappers bind
the same variable from the propagated task header so worker logs carry the
originating request id.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


def normalise_request_id(value: str | None) -> str | None:
    """Return a safe request id or ``None``.

    Only a short, control-free character set is accepted so client-supplied ids
    cannot inject newlines into logs or response headers.
    """
    if isinstance(value, str) and REQUEST_ID_PATTERN.fullmatch(value):
        return value
    return None


def new_request_id() -> str:
    return uuid.uuid4().hex


def get_request_id() -> str | None:
    return request_id_var.get()


@contextmanager
def bind_request_id(request_id: str | None) -> Iterator[str]:
    """Bind a request/correlation id for the duration of a block."""
    resolved = normalise_request_id(request_id) or new_request_id()
    token = request_id_var.set(resolved)
    try:
        yield resolved
    finally:
        request_id_var.reset(token)
