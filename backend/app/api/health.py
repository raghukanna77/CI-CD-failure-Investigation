"""Health endpoints.

Mounted at the application root, not under ``/api/v1``: probes are an
infrastructure contract consumed by load balancers and orchestrators. They must
not change when the product API version changes.

* ``GET /health``      - liveness. Answers "is the process running?" and never
  touches the database, so a DB outage does not cause the container to be
  restarted.
* ``GET /health/ready`` - readiness. Answers "can this instance serve traffic?"
  and returns 503 when PostgreSQL is unreachable.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.dependencies import get_app_settings, get_db
from app.core.exceptions import DatabaseUnavailableError
from app.schemas.health import ErrorResponse, HealthResponse, ReadinessCheck, ReadinessResponse
from app.services.health import probe_database

router = APIRouter(tags=["health"])

SettingsDep = Annotated[Settings, Depends(get_app_settings)]
DbSessionDep = Annotated[Session, Depends(get_db)]


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
def health(settings: SettingsDep) -> HealthResponse:
    return HealthResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe (includes database connectivity)",
    responses={503: {"model": ErrorResponse, "description": "Database unreachable"}},
)
def readiness(db: DbSessionDep) -> ReadinessResponse:
    result = probe_database(db)
    if not result.reachable:
        raise DatabaseUnavailableError()
    return ReadinessResponse(checks=ReadinessCheck(database="ok"))
