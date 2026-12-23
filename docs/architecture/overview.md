# Architecture overview

## Style: modular monolith

One deployable backend process, internally divided into packages with explicit
responsibilities. Modules communicate through Python function calls and shared
domain objects, not over the network.

Why: a single developer can run, test and reason about the whole system; there
is one transaction boundary per request; and no distributed failure modes exist
while the domain is still being discovered. Package boundaries give most of the
modularity benefit, and a module can be extracted into a service later if a real
scaling or team boundary appears.

See [ADR-0001](adr/0001-modular-monolith.md).

## Backend modules

| Package | Responsibility | Depends on |
|---|---|---|
| `app/api/` | HTTP transport: routing, status codes, error translation. No business logic. | `core`, `schemas`, `services` |
| `app/api/v1/` | Versioned business API (`/api/v1`). Grows per phase. | `api`, `schemas`, `services` |
| `app/core/` | Settings, logging, application exceptions, FastAPI dependency adapters. | `db` (dependencies only) |
| `app/db/` | Declarative base and engine/session factories. No FastAPI imports. | `core` |
| `app/models/` | SQLAlchemy ORM entities (Phase 3). | `db` |
| `app/schemas/` | Pydantic wire contracts, separate from ORM models. | - |
| `app/services/` | Use cases; owns transaction boundaries. | `db`, `models`, `repositories` |
| `app/repositories/` | Query encapsulation for aggregates (Phase 3). | `models` |
| `app/main.py` | Composition root: settings, engine lifecycle, routers, handlers. | everything |

Allowed import direction:

```
api  ->  services  ->  repositories  ->  models  ->  db  ->  core
```

`core` never imports `api` or `services`. This is what prevents the circular
imports that appear when exception handlers live next to exception classes.

### Health endpoints live outside `/api/v1`

`/health` and `/health/ready` are infrastructure contracts. Load balancers and
orchestrators consume them; versioning them with the product API would mean a
v2 release could break probes. Business endpoints will live under `/api/v1`.

## Request lifecycle

1. Uvicorn receives the request and calls the ASGI app.
2. Starlette resolves the route. Unknown paths raise `HTTPException(404)`.
3. FastAPI validates path/query/body input into Pydantic models. Invalid input
   raises `RequestValidationError` before the handler runs.
4. Dependencies resolve:
   - `get_app_settings` returns `app.state.settings`.
   - `get_db` checks out a session from `app.state.session_factory`.
5. The route handler calls a service function with plain arguments.
6. The service performs the use case (in later phases: DB reads/writes) and
   returns a domain result.
7. The route maps the result into a response schema.
8. `get_db`'s `finally` block closes the session and returns the connection to
   the pool.
9. If anything raised `AppError`, `app/api/errors.py` renders the standard
   error envelope. Unhandled exceptions are logged with a stack trace and
   returned as a generic `500` - internals never reach the client.

## Database connection lifecycle

- **Startup** (`lifespan`): `create_db_engine(settings)` builds the engine and
  `create_session_factory(engine)` builds the factory. Neither opens a socket.
- **Per request**: `get_db` checks out a connection lazily, then closes the
  session. `pool_pre_ping=True` discards dead connections left by a database
  restart instead of failing the first request.
- **Shutdown**: `engine.dispose()` closes the pool.
- **Migrations** are a deploy step (`alembic upgrade head`), never application
  startup.

The application deliberately does **not** fail to start when PostgreSQL is
unavailable. The process stays up (liveness `200`), the readiness probe reports
`503`, and the orchestrator stops routing traffic to it. Fail-fast startup
would turn a short database outage into a crash loop.

## Error model

- `AppError` subclasses in `app/core/exceptions.py` carry `status_code`, a
  stable machine-readable `code`, and a safe human message.
- Services raise them without importing FastAPI.
- One handler module translates them; every error response has the shape
  `{"error": {"code", "message", "details"}}`.
- Validation errors are reshaped and **do not echo input values**, because
  request bodies can contain credentials.
- `500` responses never include exception text, stack traces, SQL, or
  connection strings.

## Configuration and secrets

- One `Settings` object, validated at import time, cached with `lru_cache`.
- `DATABASE_URL` is a `SecretStr`; `hide_input_in_errors` is enabled so
  validation failures cannot print the URL.
- `.env` is git-ignored; only `.env.example` is committed.
- `alembic.ini` contains no URL; `alembic/env.py` reuses `Settings`, so
  migrations and the app cannot drift onto different databases.

## Logging

- Development: `2026-11-19 10:00:00 INFO app.main | message`
- Production: one JSON object per line (`timestamp`, `level`, `logger`,
  `message`, optional `exception`).
- Database probe failures are logged server-side with `exc_info=True`; the
  client only sees `database_unavailable`.

## Deliberate non-decisions (Phase 1)

| Not built | Why | Revisit |
|---|---|---|
| Async SQLAlchemy | Sync sessions run in FastAPI's threadpool; async adds test and reasoning complexity with no current benefit. | When concurrent log downloads dominate |
| Redis / Celery | Nothing is long-running yet. | Phase 11 (webhook/log workers) |
| Repository base class | No aggregate exists to justify it. | Phase 3 |
| `/metrics` | Observability is added when there is something meaningful to measure. | Phase 16 |
| Request-ID middleware | Useful, but not required by any current consumer. | Implemented Phase 1 |

## Scaling path (future)

1. Move log fetching/parsing to Celery workers (CPU/IO heavy, retryable).
2. Read replicas for analytics queries.
3. Partition `workflow_runs`/`evidence` by time if volume demands it.
4. Extract the investigation engine into its own service only if it needs
   independent scaling or a separate release cadence.


## Frontend (Phase 12)

The frontend is a separate Vite-built React 19 + TypeScript SPA in
`frontend/`. It talks to the same-origin `/api/v1` API (proxied by Vite in
development) using a typed client.

| Module | Responsibility |
|---|---|
| `src/api/` | Wire types mirroring Pydantic schemas; fetch client with credentials, memory-only CSRF header and standard error envelope parsing |
| `src/auth/` | Session loading (`GET /auth/me`), CSRF priming (`GET /auth/csrf`), logout, unauthorized event handling |
| `src/components/` | App shell, route guard, report renderer, job/log panel, badges/alerts/states |
| `src/pages/` | Login, repositories, workflow runs, run detail/investigation, GitHub integration, members |
| `src/lib/` | Formatting/role helpers and external URL allowlists |

Design choices:

- **No UI framework or CDN assets.** Custom CSS and system fonts keep the
  bundle small and avoid third-party runtime dependencies.
- **Server is the authority.** Role checks in the UI only disable controls;
  the API enforces RBAC and tenant scoping on every request.
- **Untrusted text stays text.** React escapes all log/evidence/report strings;
  no `dangerouslySetInnerHTML` is used, and external URLs are allowlisted.
- **CSRF token in memory only.** The token is an HMAC of the session cookie,
  returned in the `X-CSRF-Token` response header of an authenticated `GET
  /api/v1/auth/csrf`; no token is written to browser storage.
- **Polling over WebSockets.** While an investigation job is active the run
  page polls its status endpoint; this needs no extra infrastructure and
  stops on terminal states.


## API documentation (Phase 13)

The API contract is documented in `docs/api/README.md` and exported as a
committed OpenAPI 3.1 snapshot (`docs/api/openapi.json`) by
`backend/scripts/export_openapi.py`. The exporter builds the schema with
explicit test settings and placeholder environment values, so it is
deterministic and needs no database or credentials. Unit tests fail when the
snapshot drifts, when an OpenAPI path is missing from the reference, when
operation IDs/summaries/tags are malformed, or when redirect endpoints stop
documenting `302`. FastAPI serves the live schema at `/openapi.json` and
Swagger/ReDoc at `/docs` and `/redoc` when docs are enabled.
