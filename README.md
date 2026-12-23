# CI Failure Investigator

An intelligent CI/CD failure diagnosis platform. It connects to GitHub, detects
failed GitHub Actions runs, retrieves and normalises CI logs, extracts evidence,
compares failed runs with earlier successful ones, and produces an explainable
diagnosis instead of a single guessed root cause.

> **Status: Phases 0-10 complete.** Backend foundation, database schema, GitHub
> OAuth sessions/RBAC, GitHub App integration, webhook ingestion, workflow
> run/job retrieval with redacted log storage, deterministic log parsing,
> failure classification, historical comparison, evidence and root-cause
> hypotheses are implemented and tested. Background workers, the frontend and
> deployment are not implemented yet. See
> [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md).

## Technology stack

| Layer | Technology |
|---|---|
| Language | Python 3.12+ (local environment pinned to 3.13 via `.python-version`) |
| API | FastAPI + Uvicorn |
| Validation / settings | Pydantic v2, pydantic-settings |
| Database | PostgreSQL 16 |
| ORM / migrations | SQLAlchemy 2.0, Alembic, psycopg 3 |
| Tests | Pytest, HTTPX/TestClient, pytest-cov |
| Quality | Ruff, mypy |
| Local infrastructure | Docker Compose |

## Repository layout

```
ci-failure-investigator/
├── backend/
│   ├── app/
│   │   ├── api/            # HTTP layer: routers + exception handlers
│   │   ├── core/           # config, logging, exceptions, dependencies
│   │   ├── db/             # declarative base, engine/session factories
│   │   ├── models/         # SQLAlchemy models
│   │   ├── repositories/   # tenant-scoped queries
│   │   ├── schemas/        # Pydantic request/response contracts
│   │   ├── security/       # tokens, crypto, webhook HMAC, log redaction
│   │   ├── services/       # use-case logic
│   │   ├── storage/        # local / S3-compatible log storage
│   │   └── main.py         # application factory / composition root
│   ├── alembic/            # migrations
│   └── tests/              # unit + integration
├── docs/                   # architecture, database, security, ADRs
├── infrastructure/         # deployment assets (later phases)
├── docker-compose.yml      # local PostgreSQL
└── .env.example
```

The frontend (`frontend/`) is added in Phase 12.

## Prerequisites

- Python 3.12 or newer, and [uv](https://docs.astral.sh/uv/)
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
#    They must match. Suggested: openssl rand -hex 16
chmod 600 .env

# 2. PostgreSQL 16 on 127.0.0.1:5432
docker compose up -d
docker compose ps          # wait for "healthy"

# 3. Backend dependencies (creates backend/.venv)
cd backend
uv sync

# 4. Apply migrations
uv run alembic upgrade head
uv run alembic current     # -> d72dbc5f7c30 (head)

# 5. Run the API
uv run uvicorn app.main:app --reload --port 8000
```

Open <http://127.0.0.1:8000/docs> for Swagger UI.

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
| `*` | `/api/v1/auth/*` | GitHub OAuth login, callback, logout, current session |
| `*` | `/api/v1/organizations/*` | Organisations, members, repositories, GitHub installations |
| `GET/PATCH` | `/api/v1/repositories/{id}` | Repository read / monitoring toggle |
| `GET` | `/api/v1/repositories/{id}/runs[/{run_id}]` | Workflow runs, jobs, steps, log metadata |
| `POST` | `/api/v1/repositories/{id}/runs/sync` | Pull recent runs/jobs from GitHub |
| `POST` | `/api/v1/repositories/{id}/runs/{run_id}/logs` | Fetch failed-job logs for a run |
| `GET/POST` | `/api/v1/repositories/{id}/jobs/{job_id}/log` | Read redacted log / fetch from GitHub |
| `GET` | `/api/v1/repositories/{id}/jobs/{job_id}/log/analysis` | Deterministic parsed log signals |
| `GET/POST` | `/api/v1/repositories/{id}/runs/{run_id}/investigation` | Read / trigger deterministic classification, comparison, evidence and hypotheses |
| `POST` | `/api/v1/webhooks/github` | HMAC-verified GitHub webhook receiver |

Errors use one envelope: `{"error": {"code": "...", "message": "...", "details": [...]}}`.
Full API documentation is produced in Phase 13.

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
GitHub App linking columns (current head `d72dbc5f7c30`). Schema changes are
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

# Quality gates
uv run ruff check app tests
uv run mypy app
uv run --with pip-audit pip-audit
uvx bandit -r app
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `POSTGRES_PASSWORD must be set in .env` | `docker compose` cannot find `.env`; run it from the project root. |
| `DATABASE_URL must be a PostgreSQL URL` | URL scheme is wrong; use `postgresql+psycopg://...`. |
| `/health` is 200 but `/health/ready` is 503 | API is up, PostgreSQL is down. Check `docker compose ps`. |
| `password authentication failed` | The password in `DATABASE_URL` and `POSTGRES_PASSWORD` differ, or the volume was created with the old password (`docker compose down -v` destroys local data). |
| `alembic: command not found` | Run migrations through `uv run alembic ...` from `backend/`. |

## Documentation

- [Architecture overview](docs/architecture/overview.md)
- [Database design proposal](docs/database/er-diagram.md)
- [Architecture Decision Records](docs/adr/)
- [Progress log](DEVELOPMENT_PROGRESS.md)
