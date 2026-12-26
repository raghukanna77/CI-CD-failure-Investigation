"""Health / readiness use cases."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.metrics import record_readiness_check

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DatabaseProbeResult:
    reachable: bool


def probe_database(session: Session) -> DatabaseProbeResult:
    """Run a minimal query to prove the database accepts work.

    Only :class:`SQLAlchemyError` is treated as "unavailable". Anything else
    (e.g. a typo in this function) is a programming error and must surface as a
    500 instead of being silently reported as a database outage.
    """
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        # Detail stays in server logs; the HTTP response stays generic.
        logger.warning("Database readiness probe failed", exc_info=True)
        record_readiness_check("database", "unavailable")
        return DatabaseProbeResult(reachable=False)
    record_readiness_check("database", "ok")
    return DatabaseProbeResult(reachable=True)
