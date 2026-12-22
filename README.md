# CI Failure Investigator

An intelligent CI/CD failure diagnosis platform. It connects to GitHub, detects
failed GitHub Actions runs, retrieves and normalises CI logs, extracts evidence,
compares failed runs with earlier successful ones, and produces an explainable
diagnosis instead of a single guessed root cause.

> **Status: Phase 1 (backend foundation) complete.** GitHub integration, the
> investigation engine, background workers and the frontend are not implemented
> yet. See [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md).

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
│   │   ├── models/         # SQLAlchemy models (Phase 3)
│   │   ├── repositories/   # query objects (Phase 3)
│   │   ├── schemas/        # Pydantic request/response contracts
│   │   ├── services/       # use-case logic
│   │   └── main.py         # application factory / composition root
│   ├── alembic/            # migrations
│   └── tests/              # unit + integration
├── docs/                   # architecture, database, security, ADRs
├── infrastructure/         # deployment assets (later phases)
├── docker-compose.yml      # local PostgreSQL
└── .env.example
```

The frontend (`frontend/`) is added in Phase 2.

## Prerequisites

- Python 3.12 or newer, and [uv](https://docs.astral.sh/uv/)
- Docker Desktop (or any Docker engine with Compose v2)
- Git

`gh` (GitHub CLI) is **not** required yet; it becomes useful in Phase 4.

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
uv run alembic current     # -> 0001_baseline (head)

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

`DATABASE_URL` is stored as a `SecretStr`; it never appears in `repr()`,
`str()`, validation errors, or HTTP responses.

## Endpoints (Phase 1)

| Method | Path | Meaning |
|---|---|---|
| `GET` | `/health` | Liveness. Does not touch the database. |
| `GET` | `/health/ready` | Readiness. `200` when PostgreSQL answers, `503` otherwise. |
| `GET` | `/docs` | Swagger UI |
| `GET` | `/openapi.json` | OpenAPI schema |

Errors use one envelope: `{"error": {"code": "...", "message": "...", "details": [...]}}`.

## Database

```bash
cd backend
uv run alembic upgrade head       # apply
uv run alembic current            # show revision
uv run alembic check              # fail if models and migrations disagree
uv run alembic revision --autogenerate -m "describe change"
uv run alembic downgrade -1
```

No business tables exist yet. `0001_baseline` is intentionally empty; it proves
the migration pipeline works. Schema changes are **never** applied by
`Base.metadata.create_all()` at runtime.

## Tests

```bash
cd backend

# Fast suite: no database required
uv run pytest

# Include the real-PostgreSQL tests
set -a && . ../.env && set +a
TEST_DATABASE_URL="$DATABASE_URL" uv run pytest -v

# Quality gates
uv run ruff check .
uv run mypy app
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
