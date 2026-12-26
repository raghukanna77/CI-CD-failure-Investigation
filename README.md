# CI Failure Investigator

An intelligent CI/CD failure diagnosis platform. It connects to GitHub, detects
failed GitHub Actions runs, retrieves and normalises CI logs, extracts evidence,
compares failed runs with earlier successful ones, and produces an explainable
diagnosis instead of a single guessed root cause.

> **Status: Phases 0-19 complete.** Backend foundation, database schema, GitHub
> OAuth sessions/RBAC, GitHub App integration, webhook ingestion, workflow
> run/job retrieval with redacted log storage, deterministic log parsing,
> failure classification, historical comparison, evidence and root-cause
> hypotheses, Celery/Redis investigation orchestration with durable jobs,
> retries, recovery and scheduled log purge, the React/TypeScript frontend with
> CSRF protection, the API reference with a committed OpenAPI snapshot, a
> Playwright browser E2E suite against an isolated seeded stack, security
> hardening (fixed-window per-IP rate limiting backed by Redis with an
> in-process fallback, append-only audit events with an admin-only
> tenant-scoped read endpoint), observability (structured redacted JSON logs,
> request/task correlation, bounded Prometheus metrics at `/metrics` with
> production bearer-token protection), production-style Docker Compose
> deployment (non-root read-only app containers, unprivileged nginx SPA with
> restrictive CSP, internal-only PostgreSQL/Redis, one-shot migrations and a
> least-privilege runtime DB role), CI/CD (SHA-pinned GitHub Actions for
> backend/frontend/E2E/security/container-SBOM checks, Dependabot, and
> scan-clean production images), and final integration validation (clean
> local + remote CI runs, production-stack role/backup/browser smoke checks)
> are implemented and verified. Documentation polish (Phase 20) and final
> repository/GitHub sync (Phase 21) are complete; remaining **Planned** or
> external-credential-dependent work is tracked in
> [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md).

## Technology stack

| Layer | Technology |
|---|---|
| Language | Python 3.12+ (local environment pinned to 3.13 via `.python-version`) |
| API | FastAPI + Uvicorn |
| Validation / settings | Pydantic v2, pydantic-settings |
| Database | PostgreSQL 16 |
| ORM / migrations | SQLAlchemy 2.0, Alembic, psycopg 3 |
| Background jobs | Celery 5.7 + Redis 7 (broker only; PostgreSQL is source of truth) |
| Frontend | React 19, TypeScript, React Router 7, Vite 8 |
| Frontend tests | Vitest, Testing Library, jsdom; Playwright browser E2E |
| Tests | Pytest, HTTPX/TestClient, pytest-cov |
| Quality | Ruff, mypy, ESLint, TypeScript `tsc --noEmit` |
| Local infrastructure | Docker Compose |
| CI / supply chain | GitHub Actions (SHA-pinned), Dependabot, Gitleaks, Semgrep, Bandit, pip-audit, npm audit, Trivy + CycloneDX SBOM |

## Repository layout

```
ci-failure-investigator/
├── backend/
│   ├── app/
│   │   ├── api/            # HTTP layer: routers + exception handlers
│   │   ├── core/           # config, logging, exceptions, dependencies
│   │   ├── db/             # declarative base, engine/session factories
│   │   ├── models/         # SQLAlchemy models
│   │   ├── orchestration/  # Celery app, tasks, dispatcher, worker context
│   │   ├── repositories/   # tenant-scoped queries
│   │   ├── schemas/        # Pydantic request/response contracts
│   │   ├── security/       # tokens, crypto, webhook HMAC, log redaction
│   │   ├── services/       # use-case logic
│   │   ├── storage/        # local / S3-compatible log storage
│   │   └── main.py         # application factory / composition root
│   ├── alembic/            # migrations
│   └── tests/              # unit + integration
├── frontend/
│   ├── src/
│   │   ├── api/            # typed fetch client (memory-only CSRF header)
│   │   ├── auth/           # session context and provider
│   │   ├── components/     # shell, report, job/log panels, states
│   │   ├── lib/            # formatting, URL allowlists
│   │   ├── pages/          # login, repos, runs, GitHub, members
│   │   └── test/           # Vitest setup, fixtures, fetch harness
│   ├── e2e/                # Playwright specs, isolated-stack runner
│   ├── playwright.config.ts
│   ├── .env.example
│   └── vite.config.ts      # dev proxy /api and /health -> :8000
├── .github/                # CI workflow and Dependabot configuration
├── docs/                   # architecture, database, API reference, security, ADRs
├── docs/ci-cd/             # CI jobs, required checks, branch protection notes
├── docs/deployment/        # topology, proxy/TLS notes, runbook
├── infrastructure/         # PostgreSQL runtime-role init SQL
├── docker-compose.yml      # local PostgreSQL + Redis
├── docker-compose.prod.yml # production-style API/worker/beat/frontend stack
├── .gitleaks.toml          # full default ruleset + narrow test-fixture allowlist
├── CONTRIBUTING.md         # branch/commit/checklist conventions
├── SECURITY.md             # private vulnerability reporting and testing scope
└── .env.example
```

Security hardening (Phase 15): rate limits apply per resolved client IP
(`auth`, `webhook`, `mutation`, `read` buckets) with `429 rate_limited` +
`Retry-After`; check `RATE_LIMIT_*` in `.env.example`. Audit events are readable
by organisation admins/owners at
`GET /api/v1/organizations/{organization_id}/audit-logs`.

Observability (Phase 16): production logs are structured JSON with bounded,
redacted fields and a `request_id` propagated into Celery task headers; every
response carries `X-Request-ID`. `GET /metrics` exposes bounded Prometheus
metrics (HTTP, rate-limit, readiness, webhook, investigation, purge). It is
enabled in development/test and disabled by default in production; enabling it
in production requires `METRICS_ENABLED=true` and `METRICS_BEARER_TOKEN`
(`Authorization: Bearer <token>`). See
[ADR-0006](docs/adr/0006-observability.md) and
[frontend/README.md](frontend/README.md) for frontend pages, security model
and commands.

## Prerequisites

- Python 3.12 or newer, and [uv](https://docs.astral.sh/uv/)
- Node.js 24 and npm 11 (for the frontend)
- Docker Desktop (or any Docker engine with Compose v2)
- Git

`gh` (GitHub CLI) is optional; it is only useful when creating the GitHub App
and OAuth App described in `.env.example`.

## Local setup

```bash
git clone <your-repo-url> ci-failure-investigator
cd ci-failure-investigator

# 1. Local configuration (never commit .env)
cp .env.example .env
#    Replace POSTGRES_PASSWORD and the password inside DATABASE_URL.
#    Replace REDIS_PASSWORD and the password inside REDIS_URL.
#    They must match. Suggested: openssl rand -hex 16
chmod 600 .env

# 2. PostgreSQL 16 (127.0.0.1:5432) and Redis 7 (127.0.0.1:6379)
docker compose up -d
docker compose ps          # wait for "healthy"

# 3. Backend dependencies (creates backend/.venv)
cd backend
uv sync

# 4. Apply migrations
uv run alembic upgrade head
uv run alembic current     # -> 8b6f4c2a91d3 (head)

# 5. Run the API (inline orchestration by default)
uv run uvicorn app.main:app --reload --port 8000
```

To enable queued investigations, set `ORCHESTRATION_BACKEND=celery` and
`REDIS_URL` (for example in `.env`), then run a worker and Beat scheduler in
separate terminals from `backend/`:

```bash
uv run celery -A app.orchestration.celery_app:celery_app worker -Q investigations --loglevel=INFO
uv run celery -A app.orchestration.celery_app:celery_app beat --loglevel=INFO
```

Celery mode auto-enqueues failed workflow runs (completed with a failed
conclusion) only for repositories with monitoring enabled and non-suspended
installations. Broker failure never fails a webhook; the durable job remains
queued for recovery. Production requires `ORCHESTRATION_BACKEND=celery` and
`REDIS_URL`; eager execution is rejected in production.

### Production-style deployment (Phase 17)

The single-host production reference stack lives in `docker-compose.prod.yml`:
non-root read-only API/worker/beat containers, unprivileged nginx serving the
built SPA with CSP/security headers and proxying `/api` and `/health`, internal
PostgreSQL/Redis, one-shot migration + least-privilege runtime-role setup, and
only the frontend published on `127.0.0.1:8080` for an external TLS proxy.
Configuration uses a `0600` `.env.production` (start from `.env.example`).

```bash
cp .env.example .env.production && chmod 600 .env.production  # edit secrets/URLs
docker compose --env-file .env.production -f docker-compose.prod.yml build
docker compose --env-file .env.production -f docker-compose.prod.yml up -d
docker compose --env-file .env.production -f docker-compose.prod.yml ps
```

See [docs/deployment/README.md](docs/deployment/README.md) for topology,
configuration, TLS/ingress/`/metrics` notes, verified checks and remaining
**Planned** controls, and
[docs/deployment/RUNBOOK.md](docs/deployment/RUNBOOK.md) for backups, restores,
rollback, secret rotation and incident procedures. No public host/TLS proxy was
provisioned. CI runs on GitHub Actions (Phase 18); see
[docs/ci-cd/README.md](docs/ci-cd/README.md).

### CI/CD (Phase 18)

`.github/workflows/ci.yml` runs on pushes/PRs to `main`, weekly, and manually
with a read-only `GITHUB_TOKEN` (`permissions: contents: read`). Six checks
cover workflow lint (actionlint), backend checks (PostgreSQL/Redis services,
Ruff, mypy, migrations, OpenAPI drift, full pytest), frontend checks
(typecheck, ESLint, Vitest, build, `npm audit`), security scans (Gitleaks,
Semgrep, Bandit, pip-audit), container builds with Trivy HIGH/CRITICAL scans
and CycloneDX SBOM artifacts, and Playwright E2E against an isolated seeded
`cifi_e2e` stack. Actions and scanner images are pinned by commit SHA/digest;
no registry pushes, signing or production secrets are used. Dependabot checks
`uv`, npm, GitHub Actions and Docker/Docker Compose manifests weekly. Branch
protection and deployment automation remain **Planned** (see
[docs/ci-cd/README.md](docs/ci-cd/README.md)).

In a second terminal, start the frontend:

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173, proxies /api and /health to :8000
```

Open <http://localhost:5173> for the app or <http://127.0.0.1:8000/docs> for
Swagger UI. GitHub OAuth credentials are required for sign-in
(`GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`,
`GITHUB_OAUTH_REDIRECT_URI`, `SECRET_KEY`, `FRONTEND_URL`); without them the
login endpoint returns `503 oauth_not_configured`.

## Configuration

All configuration is read from environment variables, optionally via the
project-root `.env` (a `backend/.env` overrides it). Nothing is hardcoded.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DATABASE_URL` | yes | - | PostgreSQL URL. `postgresql://` is normalised to the psycopg 3 driver. |
| `ENVIRONMENT` | no | `development` | `development`, `test`, `staging`, `production`. |
| `DEBUG` | no | `false` | Rejected when `ENVIRONMENT=production`. |
| `LOG_LEVEL` | no | `INFO` | Root log level. JSON logs are emitted in production. |
| `API_V1_PREFIX` | no | `/api/v1` | Versioned business API prefix. |
| `DB_ECHO` | no | `false` | SQL echo; keep off in production. |
| `DB_POOL_SIZE` | no | `5` | SQLAlchemy pool size (1-50). |
| `DB_MAX_OVERFLOW` | no | `10` | Extra connections above the pool (0-100). |
| `DB_POOL_TIMEOUT_SECONDS` | no | `30` | Seconds to wait for a free connection. |
| `LOG_STORAGE_BACKEND` | no | `local` | `local` filesystem or `s3` (requires the optional `s3` extra / `boto3`). |
| `LOG_STORAGE_LOCAL_ROOT` | no | `var/logs` | Root directory for local log artifacts (redacted, mode `0600`). |
| `LOG_MAX_BYTES` | no | `20000000` | Maximum downloaded log size; oversized logs are rejected. |
| `LOG_MAX_LINES` | no | `200000` | Maximum retained log lines before truncation. |
| `LOG_PARSE_MAX_LINE_CHARS` | no | `16384` | Per-line cap while parsing stored logs into signals. |
| `LOG_RESPONSE_MAX_BYTES` | no | `1000000` | Maximum log bytes returned by the read endpoint. |
| `LOG_RETENTION_DAYS` | no | `30` | Expiry written to each stored log's metadata. |
| `ORCHESTRATION_BACKEND` | no | `inline` | `inline` (synchronous manual path) or `celery` (required in production). |
| `REDIS_URL` | when celery | - | Redis broker URL (`redis://`/`rediss://`, `SecretStr`); required for non-eager Celery. |
| `CELERY_TASK_QUEUE` | no | `investigations` | Queue name for all orchestration tasks. |
| `CELERY_TASK_ALWAYS_EAGER` | no | `false` | Test-only inline task execution; rejected in production. |
| `INVESTIGATION_MAX_ATTEMPTS` | no | `3` | Maximum attempts before a job is marked `failed`. |
| `INVESTIGATION_RETRY_BASE_SECONDS` / `INVESTIGATION_RETRY_MAX_SECONDS` | no | `15` / `300` | Exponential retry backoff bounds. |
| `INVESTIGATION_TASK_SOFT_TIME_LIMIT_SECONDS` / `INVESTIGATION_TASK_TIME_LIMIT_SECONDS` | no | `120` / `180` | Celery task soft/hard time limits. |
| `INVESTIGATION_REQUEUE_AFTER_SECONDS` / `INVESTIGATION_STALE_TIMEOUT_SECONDS` | no | `600` / `900` | Recovery timings for stuck queued/running jobs. |
| `INVESTIGATION_RECOVERY_INTERVAL_SECONDS` | no | `120` | Beat schedule interval for stale-job recovery. |
| `LOG_PURGE_INTERVAL_MINUTES` / `LOG_PURGE_BATCH_SIZE` / `LOG_PURGE_MAX_BATCHES` | no | `60` / `100` / `10` | Scheduled expired-log purge settings. |

GitHub OAuth, GitHub App, webhook and S3 settings are documented with defaults
and comments in [.env.example](.env.example) and
[docs/security/SECURITY_ARCHITECTURE.md](docs/security/SECURITY_ARCHITECTURE.md).

`DATABASE_URL` is stored as a `SecretStr`; it never appears in `repr()`,
`str()`, validation errors, or HTTP responses.

## Endpoints

| Method | Path | Meaning |
|---|---|---|
| `GET` | `/health` | Liveness. Does not touch the database. |
| `GET` | `/health/ready` | Readiness. `200` when PostgreSQL answers, `503` otherwise. |
| `GET` | `/docs` | Swagger UI (disabled in production unless `DOCS_ENABLED=true`) |
| `GET` | `/openapi.json` | OpenAPI schema |
| `*` | `/api/v1/auth/*` | GitHub OAuth login, callback, logout, current session, `GET /csrf` token header |
| `*` | `/api/v1/organizations/*` | Organisations, members, repositories, GitHub installations |
| `GET/PATCH` | `/api/v1/repositories/{id}` | Repository read / monitoring toggle |
| `GET` | `/api/v1/repositories/{id}/runs[/{run_id}]` | Workflow runs, jobs, steps, log metadata |
| `POST` | `/api/v1/repositories/{id}/runs/sync` | Pull recent runs/jobs from GitHub |
| `POST` | `/api/v1/repositories/{id}/runs/{run_id}/logs` | Fetch failed-job logs for a run |
| `GET/POST` | `/api/v1/repositories/{id}/jobs/{job_id}/log` | Read redacted log / fetch from GitHub |
| `GET` | `/api/v1/repositories/{id}/jobs/{job_id}/log/analysis` | Deterministic parsed log signals |
| `GET/POST` | `/api/v1/repositories/{id}/runs/{run_id}/investigation` | Read / trigger deterministic classification, comparison, evidence and hypotheses (manual/inline path) |
| `POST` | `/api/v1/repositories/{id}/runs/{run_id}/investigation/queue` | Enqueue a durable investigation job (`force`; developer) |
| `GET` | `/api/v1/repositories/{id}/runs/{run_id}/investigation/status` | Read investigation job status (viewer) |
| `POST` | `/api/v1/webhooks/github` | HMAC-verified GitHub webhook receiver |

Errors use one envelope: `{"error": {"code": "...", "message": "...", "details": [...]}}`.
Cookie-authenticated mutations require the `X-CSRF-Token` header issued by
`GET /api/v1/auth/csrf`; missing or mismatched tokens return
`403 csrf_failed`. The webhook endpoint authenticates with HMAC instead and is
exempt.

See [docs/api/README.md](docs/api/README.md) for the full endpoint reference,
roles/tenancy rules, error codes, request/response examples and webhook
contract. The committed OpenAPI 3.1 snapshot is
[docs/api/openapi.json](docs/api/openapi.json); regenerate it after route or
schema changes with:

```bash
cd backend
uv run python scripts/export_openapi.py ../docs/api/openapi.json
```

## Database

```bash
cd backend
uv run alembic upgrade head       # apply
uv run alembic current            # show revision
uv run alembic check              # fail if models and migrations disagree
uv run alembic revision --autogenerate -m "describe change"
uv run alembic downgrade -1
```

The core domain schema (18 tables) is created by
`35845be52e60_add_core_domain_schema`; later migrations add auth sessions and
GitHub App linking columns and investigation job failure counts (current head
`8b6f4c2a91d3`). Schema changes are
**never** applied by `Base.metadata.create_all()` at runtime.

## Tests

```bash
cd backend

# Fast suite: database-backed tests are skipped without TEST_DATABASE_URL
uv run pytest

# Include the real-PostgreSQL tests (create a separate cifi_test database;
# the suite truncates its tables, so never point TEST_DATABASE_URL at dev data)
set -a && . ../.env && set +a
export TEST_DATABASE_URL="${DATABASE_URL%/*}/cifi_test"
uv run pytest

# API documentation drift checks
uv run pytest tests/unit/test_openapi_safety.py tests/unit/test_openapi_docs.py

# Quality gates
uv run ruff format --check app tests scripts
uv run ruff check app tests scripts
uv run mypy app
uv run --with pip-audit pip-audit
uvx bandit -r app
```

Frontend checks:

```bash
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
npm audit --audit-level=high
```

Browser E2E (Playwright) runs against a real but isolated local stack:
PostgreSQL database `cifi_e2e`, FastAPI on `127.0.0.1:8000` in Celery mode, a
real Celery worker consuming the isolated `cifi-e2e-investigations` queue from
Redis, and the Vite dev server on `localhost:5173`. The runner seeds the
database through `backend/scripts/seed_e2e.py`, which refuses any database
name not ending in `_e2e` or `_test`. Prerequisites: Docker Compose
PostgreSQL/Redis are running and Chromium is installed once with
`npx playwright install chromium`.

```bash
cd frontend
npm run test:e2e          # exits non-zero if any spec fails; logs/traces kept on failure
npm run test:e2e:headed   # same, visible browser
```

E2E tests use pre-seeded, server-side test sessions written to the gitignored
`frontend/e2e/.tmp/fixtures.json`; there is no production auth bypass, and
tests never call live GitHub. Traces/screenshots go to `test-results/` and
diagnostic service logs to `e2e/.tmp/` (both gitignored) on failure.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `POSTGRES_PASSWORD must be set in .env` | `docker compose` cannot find `.env`; run it from the project root. |
| `DATABASE_URL must be a PostgreSQL URL` | URL scheme is wrong; use `postgresql+psycopg://...`. |
| `/health` is 200 but `/health/ready` is 503 | API is up, PostgreSQL is down. Check `docker compose ps`. |
| `password authentication failed` | The password in `DATABASE_URL` and `POSTGRES_PASSWORD` differ, or the volume was created with the old password (`docker compose down -v` destroys local data). |
| `alembic: command not found` | Run migrations through `uv run alembic ...` from `backend/`. |
| `503 orchestration_not_configured` on queue endpoint | `ORCHESTRATION_BACKEND=inline`; set `celery` + `REDIS_URL` and run a worker. |
| Queue endpoint/job shows `queue_unavailable` | Redis is down or credentials differ; check `docker compose ps` and `REDIS_URL`; recovery re-publishes stale queued jobs. |
| Celery worker cannot connect | Worker must load the same `.env` (`REDIS_URL` matching `REDIS_PASSWORD`); run from `backend/` with `ORCHESTRATION_BACKEND=celery`. |
| `403 csrf_failed` from the browser | The `X-CSRF-Token` header is missing or stale; reload the app or call `GET /api/v1/auth/csrf` with the session cookie. The frontend refreshes and retries once automatically. |
| Login redirects to the wrong origin | `FRONTEND_URL` must match the URL opened in the browser (`http://localhost:5173`, not `http://127.0.0.1:5173`). |
| Browser CORS error in dev | Open the app through the Vite dev server (`npm run dev`) so `/api` is proxied same-origin; if serving on a separate origin, set `CORS_ALLOW_ORIGINS` explicitly. |

## Documentation

- [API reference](docs/api/README.md) ([OpenAPI snapshot](docs/api/openapi.json))
- [Architecture overview](docs/architecture/overview.md)
- [Database design proposal](docs/database/er-diagram.md)
- [Security threat model](docs/security/THREAT_MODEL.md) and
  [security architecture](docs/security/SECURITY_ARCHITECTURE.md)
- [Deployment guide](docs/deployment/README.md) and [runbook](docs/deployment/RUNBOOK.md)
- [CI/CD guide](docs/ci-cd/README.md)
- [Frontend guide](frontend/README.md)
- [Contributing guide](CONTRIBUTING.md) and [security policy](SECURITY.md)
- [Architecture Decision Records](docs/adr/)
- [Agent skills policy](docs/security/SKILLS.md)
- [Changelog](CHANGELOG.md) and [progress log](DEVELOPMENT_PROGRESS.md)

## License

No open-source license has been selected for this repository yet. Until the
repository owner adds a `LICENSE` file, all rights are reserved; contact the
owner before redistributing or reusing the code.
