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

See [ADR-0001](../adr/0001-modular-monolith.md).

## Backend modules

| Package | Responsibility | Depends on |
|---|---|---|
| `app/api/` | HTTP transport: routing, status codes, error translation. No business logic. | `core`, `schemas`, `services` |
| `app/api/v1/` | Versioned business API (`/api/v1`). | `api`, `schemas`, `services` |
| `app/core/` | Settings, logging, application exceptions, FastAPI dependency adapters. | `db` (dependencies only) |
| `app/db/` | Declarative base and engine/session factories. No FastAPI imports. | `core` |
| `app/models/` | SQLAlchemy ORM entities. | `db` |
| `app/schemas/` | Pydantic wire contracts, separate from ORM models. | - |
| `app/services/` | Use cases; owns transaction boundaries. | `db`, `models`, `repositories` |
| `app/repositories/` | Tenant-scoped query encapsulation. | `models` |
| `app/main.py` | Composition root: settings, engine lifecycle, routers, handlers. | everything |

Allowed import direction:

```
api  ->  services  ->  repositories  ->  models  ->  db  ->  core
```

`core` never imports `api` or `services`. This is what prevents the circular
imports that appear when exception handlers live next to exception classes.

### Health and metrics endpoints live outside `/api/v1`

`/health`, `/health/ready` and `/metrics` are infrastructure contracts. Load
balancers, orchestrators and Prometheus scrapers consume them; versioning them
with the product API would mean a v2 release could break probes or dashboards.
Business endpoints live under `/api/v1`.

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

## Logging and observability (Phase 16)

- **Formats:** development uses a readable text format; production emits one
  JSON object per line (`timestamp`, `level`, `logger`, `message`,
  `request_id`, optional `exception` and structured fields).
- **Structured events:** `log_event(logger, level, event, **fields)` attaches
  safe lower-case fields. The formatter drops unsafe field names, redacts
  sensitive key names, recursively sanitises nested mappings/lists with
  bounded depth/size, strips control characters, truncates values/messages and
  applies the same pattern-based secret redaction used for CI logs.
- **Request correlation:** every response carries `X-Request-ID` (validated
  `[A-Za-z0-9._-]{1,64}` or generated). `RequestObservabilityMiddleware`
  emits one `http.request.completed` access event per request with method,
  matched route template (or `unmatched`), status and duration; health probes
  and `/metrics` scrapes are skipped. Query strings, headers, IPs, user ids
  and tenant ids are never logged.
- **Worker correlation:** `CeleryTaskDispatcher` propagates the request id in
  Celery task `headers`; task wrappers bind it into the same `ContextVar` (or
  fall back to the Celery task id) and emit structured task start/finish/retry
  events with safe ids, outcome enums, counts and durations. Worker logging is
  configured with the same formatter in `build_worker_context`.
- **Metrics:** `app/core/metrics.py` is a dependency-free, thread-safe,
  bounded Prometheus text registry. `GET /metrics` exposes HTTP request
  counters/duration histogram/in-flight gauge, rate-limit rejections and
  backend errors, readiness outcomes, webhook outcomes, investigation outcomes
  and purged log counts. Labels use fixed enums or route templates, never raw
  paths, ids, IPs, tokens or log content; each metric caps distinct series.
  Metrics are per process and reset on restart.
- **Metrics access:** enabled by default in development/test; disabled in
  production unless `METRICS_ENABLED=true` and `METRICS_BEARER_TOKEN` are set
  (startup validation rejects enabling without a token). Requests must send
  `Authorization: Bearer <token>` (constant-time digest comparison); responses
  use `Cache-Control: no-store`. Restrict `/metrics` at the ingress/network
  layer as well.
- **Probes:** database probe failures are logged server-side with
  `exc_info=True`; the client only sees `database_unavailable`.
- **Not built yet:** centralized log shipping/retention, distributed tracing
  spans, an error-tracking SDK (no collector/credentials), worker HTTP metrics
  endpoints, and audit-log retention/purge. See
  [ADR-0006](../adr/0006-observability.md).

## Deliberate non-decisions

| Not built | Why | Revisit |
|---|---|---|
| Async SQLAlchemy | Sync sessions run in FastAPI's threadpool; async adds test and reasoning complexity with no current benefit. | When concurrent log downloads dominate |
| Repository base class | Query modules are plain functions; no inheritance hierarchy is justified yet. | When multiple aggregates need shared query behaviour |
| Microservices split | A modular monolith keeps transactions and local reasoning simple; API and Celery workers are already separate scalable processes. | When a module needs an independent scaling or release cadence |

## Scaling path

- Log fetching, parsing, classification, comparison, evidence and hypothesis
  generation run in Celery workers when `ORCHESTRATION_BACKEND=celery`;
  PostgreSQL holds durable `investigation_jobs` and reports, while Redis is only
  the broker and shared rate-limit store. API, worker and Beat are separate
  processes sharing the `log_data` volume on a single host.
- Future options: read replicas for analytics queries; partition
  `workflow_runs`/`evidence` by time if volume demands it; use S3-compatible log
  storage for multi-host deployments; extract the investigation engine into its
  own service only if it needs independent scaling or a separate release
  cadence.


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


## Deployment topology (Phase 17)

Local development runs PostgreSQL and Redis in `docker-compose.yml` and the API
/ Vite dev server on the host. The production-style single-host stack is
`docker-compose.prod.yml`: an unprivileged nginx container serves the built
static SPA and proxies same-origin `/api` and `/health*` to the API; the API,
Celery worker and Beat run as non-root uid `10001` with read-only root
filesystems and dropped capabilities; PostgreSQL and Redis are internal-only;
one-shot `migrate` and `db-init` jobs apply Alembic migrations and create the
least-privilege `cifi_app` runtime DB role. Raw logs use a shared `log_data`
volume on one host or S3-compatible storage for multi-host deployments. TLS is
terminated by an external proxy/ingress that is not provisioned by this repo.
See [docs/deployment/README.md](../deployment/README.md).


## CI/CD (Phase 18)

`.github/workflows/ci.yml` provides six required checks on pushes/PRs to
`main`, a weekly schedule and manual dispatch: `Workflow lint` (actionlint),
`Backend checks` (ruff, mypy, migrations, OpenAPI drift, full pytest against
PostgreSQL 16 + Redis 7 services), `Frontend checks` (typecheck, lint, Vitest,
build, npm audit), `Security scans` (Gitleaks full history, Semgrep, Bandit,
pip-audit), `Container build and scan` (Buildx image builds, Trivy
HIGH/CRITICAL scan and CycloneDX SBOM upload; no registry push) and
`Playwright E2E` (isolated seeded `cifi_e2e` stack with a real Celery worker).
The workflow is read-only (`permissions: contents: read`), pins all Actions by
commit SHA and scanner images by digest, disables checkout credential
persistence and cancels superseded PR runs. `.github/dependabot.yml` covers
`uv`, npm, GitHub Actions, Docker and Docker Compose manifests weekly.
Branch protection with the six required checks and repository security
settings are owner-reported configured on `main` (2026-12-27; Dependency graph
independently corroborated by public `/dependency-graph/sbom` `200`; independent
verification via admin access and a post-enablement PR CI run pending).
Automated deployment remains **Planned**; see
[docs/ci-cd/README.md](../ci-cd/README.md).


## Final integration validation (Phase 19)

Phase 19 re-ran the complete local verification suite, observed successful
remote GitHub Actions runs, and smoke-tested the production-style Compose stack
including runtime-role probes, backup/restore and a Chromium login/CSP check.
The consolidated matrix and remaining **Planned**/external gaps are recorded in
[DEVELOPMENT_PROGRESS.md](../../DEVELOPMENT_PROGRESS.md) Phase 19.
