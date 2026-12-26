"""Application entry point.

Composition root: the only place that wires configuration, the database engine,
routers and exception handlers together.

Startup intentionally does **not** open a database connection. A database
outage should fail the readiness probe (503) and let the orchestrator route
around the instance - not crash-loop the process. Schema creation is Alembic's
job, never ``Base.metadata.create_all()`` at runtime.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import register_exception_handlers
from app.api.health import router as health_router
from app.api.metrics import router as metrics_router
from app.api.middleware import register_middleware
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import create_db_engine, create_session_factory
from app.orchestration.dispatcher import build_task_dispatcher
from app.security.rate_limit import build_rate_limiter

logger = logging.getLogger(__name__)

DESCRIPTION = """
Backend API for **CI Failure Investigator**, a platform that diagnoses failed
GitHub Actions runs with traceable, deterministic evidence instead of guesswork.

## Authentication and sessions

Browsers sign in with a GitHub OAuth App. The callback creates a server-side
session and sets an `HttpOnly`, `SameSite=Lax` session cookie (`cifi_session`),
which is `Secure` in production. Browser clients never receive GitHub tokens.

## CSRF for cookie-authenticated mutations

After sign-in, browsers call `GET /api/v1/auth/csrf` and echo the returned
`X-CSRF-Token` header on every `POST`, `PUT`, `PATCH` and `DELETE` request.
The token is a per-session HMAC kept in memory by the frontend. Missing or
mismatched tokens return `403` with error code `csrf_failed`. The GitHub
webhook endpoint is exempt because it authenticates with HMAC-SHA256 over the
raw request body.

## Errors and limits

Every error uses the envelope
`{"error": {"code": "...", "message": "...", "details": [...]}}`; validation
details never echo submitted values. Request bodies are capped by
`MAX_REQUEST_BODY_BYTES`. Full endpoint reference, role matrix, examples and
error codes live in `docs/api/README.md`; the generated schema is available at
`/openapi.json` when docs are enabled.

## Observability

Every response carries `X-Request-ID`; API logs are structured JSON in
production with bounded/redacted fields. `GET /metrics` exposes per-process
Prometheus metrics; it is disabled by default in production and requires
`Authorization: Bearer <METRICS_BEARER_TOKEN>` when configured.
"""

OPENAPI_TAGS = [
    {
        "name": "auth",
        "description": "GitHub OAuth login, server-side session lifecycle and CSRF token issuance.",
    },
    {
        "name": "organizations",
        "description": "Organisations, membership roles and organisation-scoped repositories.",
    },
    {
        "name": "repositories",
        "description": "Repository metadata and monitoring settings.",
    },
    {
        "name": "github-app",
        "description": "GitHub App installation linking, repository sync and unlinking.",
    },
    {
        "name": "workflows",
        "description": (
            "Workflow runs, jobs, steps, redacted log retrieval/storage and deterministic "
            "log signal analysis."
        ),
    },
    {
        "name": "investigations",
        "description": (
            "Deterministic failure classification, historical comparison, evidence, "
            "hypotheses and durable queued investigation jobs."
        ),
    },
    {
        "name": "webhooks",
        "description": "HMAC-verified GitHub App webhook ingestion.",
    },
    {
        "name": "health",
        "description": "Liveness and readiness probes mounted at the application root.",
    },
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    engine = create_db_engine(settings)
    app.state.db_engine = engine
    app.state.session_factory = create_session_factory(engine)
    logger.info(
        "Started %s v%s (environment=%s, metrics_enabled=%s)",
        settings.app_name,
        settings.app_version,
        settings.environment,
        settings.metrics_enabled_resolved,
    )
    try:
        yield
    finally:
        await app.state.rate_limiter.aclose()
        engine.dispose()
        logger.info("Database engine disposed; shutdown complete")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Application factory.

    Tests call this directly with overridden settings; production uses the
    module-level ``app`` below.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_output=settings.is_production)

    docs_enabled = settings.docs_enabled_resolved
    app = FastAPI(
        title=settings.app_name,
        description=DESCRIPTION,
        version=settings.app_version,
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.settings = settings
    app.state.task_dispatcher = build_task_dispatcher(settings)
    app.state.rate_limiter = build_rate_limiter(settings)

    register_middleware(app, settings=settings, rate_limiter=app.state.rate_limiter)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(metrics_router)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
