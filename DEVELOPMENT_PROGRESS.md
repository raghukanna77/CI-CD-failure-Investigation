# Development progress

Last updated: 2026-12-22

## Phase status

| Phase | Scope | Status |
|---|---|---|
| 0 | Repository & environment audit | **Complete** |
| 1 | Backend foundation (config, DB, Alembic, health, tests) | **Complete** |
| 2 | Database design, models, migrations, tenant-scoped queries | **Complete** |
| 3 | Authentication & authorization (OAuth, sessions, RBAC) | In progress |
| 4 | GitHub App integration | Not started |
| 5 | Webhook ingestion | Not started |
| 6 | Workflow & log retrieval, storage, redaction | Not started |
| 7 | Log normalization & parsing | Not started |
| 8 | Failure classification | Not started |
| 9 | Historical comparison | Not started |
| 10 | Evidence & root-cause hypotheses | Not started |
| 11 | Investigation orchestration (Celery/Redis) | Not started |
| 12 | Frontend application | Not started |
| 13 | API design & documentation | Not started |
| 14 | Testing & quality engineering | Not started |
| 15 | Security hardening | In progress (continuous) |
| 16 | Observability & reliability | Partial (structured logs, request IDs) |
| 17 | Dockerization & deployment | Not started |
| 18 | CI/CD | Not started |
| 19 | Final integration & validation | Not started |
| 20 | Documentation & repository quality | In progress |
| 21 | Git & GitHub management | In progress |

## Phase 0 - audit results

| Item | Result |
|---|---|
| OS | macOS 26.6.2 (arm64) |
| Git | 2.50.1 (Apple Git-155) |
| Python (system) | 3.15.0 |
| Python (project) | 3.13.16, managed by uv |
| uv | 0.13.9 |
| Node / npm | 24.13.1 / 11.8.0 |
| Docker / Compose | 28.3.3 / v2.39.2-desktop.1 |
| GitHub CLI (`gh`) | **Not installed** - not required until GitHub App setup |
| Project path | `/Users/kannansivakumar/ci-failure-investigator` (independent repo) |
| Remote | `https://github.com/raghukanna77/CI-CD-failure-Investigation.git` (empty at fetch time) |

Decisions:

1. Independent repository; the old `~/CI:CD failure-Invest` folder was left
   untouched and the problem statement copied to `docs/problem-statement.md`.
2. Python 3.13 via `uv` for wheel availability and reproducibility.
3. PostgreSQL 16 in Docker bound to `127.0.0.1:5432` only.

**Open housekeeping item:** the home directory is itself a git repo
(`Karvantana-Main`). A nested repo can be staged accidentally from `~`.
Recommended: add `ci-failure-investigator/` to `~/.gitignore` (needs approval).

## Phase 1 - backend foundation (complete)

```
backend/
├── app/
│   ├── api/
│   │   ├── errors.py            exception -> HTTP envelope
│   │   ├── health.py            /health, /health/ready
│   │   ├── middleware.py        request id, security headers, body limit, CORS
│   │   └── v1/router.py         versioned router (business API)
│   ├── core/
│   │   ├── config.py            Settings (SecretStr, validation, .env)
│   │   ├── dependencies.py      get_app_settings, get_db
│   │   ├── exceptions.py        AppError hierarchy
│   │   ├── logging.py           text / JSON formatter + request id filter
│   │   └── request_context.py   ContextVar for request id
│   ├── db/
│   │   ├── base.py              DeclarativeBase + naming convention
│   │   └── session.py           engine & session factory (no FastAPI)
│   ├── models/                  domain models (Phase 2)
│   ├── repositories/            tenant-scoped queries (Phase 2)
│   ├── schemas/health.py        response contracts
│   ├── services/health.py       SELECT 1 probe
│   └── main.py                  app factory + lifespan
├── alembic/versions/
│   ├── 0001_baseline.py
│   └── 35845be52e60_add_core_domain_schema.py
├── alembic.ini
├── pyproject.toml
├── .python-version              3.13
└── tests/                       46 tests
```

Phase 1 acceptance (verified earlier):

- `/health` 200 without DB; `/health/ready` 200 with DB, 503 without.
- Alembic upgrade/current/check verified against PostgreSQL 16.
- Invalid configuration rejected without echoing secrets.
- `.env` and `.venv` ignored by Git.

## Phase 2 - database (complete)

### Implemented

- 18 tables in `backend/app/models/`: `users`, `organizations`,
  `organization_members`, `github_installations`, `repositories`,
  `workflow_runs`, `workflow_jobs`, `workflow_steps`, `workflow_logs`,
  `webhook_deliveries`, `audit_logs`, `investigation_jobs`,
  `investigation_reports`, `failure_classifications`, `evidence_items`,
  `root_cause_hypotheses`, `hypothesis_evidence`, `historical_comparisons`.
- Shared mixins: UUID PKs (`gen_random_uuid()`), UTC timestamps.
- Value-backed string enums with `CHECK` constraints (`native_enum=False`).
- Constraints: unique webhook `delivery_id`, unique
  `(repository_id, github_run_id, run_attempt)`, unique
  `(investigation_report_id, rank)`, one investigation job per workflow run,
  confidence/relevance range checks, composite-PK evidence links.
- Cascades and `SET NULL` policies as documented in
  `docs/database/er-diagram.md`.
- Tenant-scoped repositories:
  `app/repositories/organizations.py`, `app/repositories/github_repositories.py`.
- Tests: `tests/integration/test_models.py` (8), `test_tenancy.py` (3) against
  real PostgreSQL; skipped without `TEST_DATABASE_URL`.

### Commands executed and actual results

```text
$ uv run alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade 0001_baseline -> 35845be52e60, add core domain schema

$ uv run alembic current
35845be52e60 (head)

$ uv run alembic downgrade base && uv run alembic upgrade head
INFO  [alembic.runtime.migration] Running downgrade 35845be52e60 -> 0001_baseline
INFO  [alembic.runtime.migration] Running upgrade 0001_baseline -> 35845be52e60

$ uv run alembic check
No new upgrade operations detected.

$ psql -tAc "select count(*) from information_schema.tables where table_schema='public'"
19   # 18 domain tables + alembic_version
```

### Security gate S1 (completed alongside Phase 2)

- Installed reviewed skills: `security-threat-model`, `ci-cd-security`,
  `security-audit` into `.agents/skills/` with `skills-lock.json`.
  `api-security-testing` (Strix) deferred; two requested skill repos are 404.
  See `docs/security/SKILLS.md`.
- Upgraded `pytest` 8.4.2 -> 9.2.0 (fixes `PYSEC-2026-1845`);
  `pip-audit` -> "No known vulnerabilities found".
- Added HTTP hardening with tests:
  - security headers on every response (CSP on API, HSTS in production);
  - `/docs`, `/redoc`, `/openapi.json` disabled in production by default and
    configurable via `DOCS_ENABLED`;
  - `X-Request-ID` validation/generation, echoed on all responses including
    404/413, injected into log records;
  - request body size limit (1 MB default, chunked bodies counted) -> `413`
    with the standard error envelope;
  - deny-by-default CORS; explicit origins only (`*` rejected at startup).

## Security integration

### Threat model

`docs/security/THREAT_MODEL.md`: 20 threats, 9 trust boundaries, risk register.
Implemented controls: T08 (secret leakage via logs/errors), T12 (health payload
disclosure), T16 (SQL injection by construction); T15/rate limiting remains
planned (Phase 5/11).

### Baseline scans

```text
$ uv run --with pip-audit pip-audit
No known vulnerabilities found

$ uvx bandit -r app -f json
errors: 0
results: 0
```

## Known issues

1. **Starlette deprecation warning** during tests:
   `Using httpx with starlette.testclient is deprecated; install httpx2 instead.`
   Comes from the installed FastAPI/Starlette combination, not project code.
2. `gh` CLI is missing; only needed for GitHub App setup.
3. Home-directory git repo contains this project as an untracked directory.
4. `docker-compose.yml` currently defines PostgreSQL only; Redis arrives in
   Phase 11 when a broker is required.
5. `pytest` collection of DB tests requires `TEST_DATABASE_URL`; without it
   those tests are skipped (by design).

## Technical debt

| Item | Why acceptable now | When |
|---|---|---|
| No backend `Dockerfile` | App runs from uv locally | Phase 17 |
| No CI workflow | Workflows arrive with Docker/CI phase | Phase 18 |
| No `import-linter` boundary enforcement | Modules still small | Phase 12+ |
| No rate limiting | Not publicly exposed | Phase 5/15 |
| No auth yet | No business data exposed | Phase 3 (next) |
| Log storage backend not chosen | Needed only when fetching logs | Phase 6 |

## Outstanding decisions

1. **Log storage backend** - local filesystem for development, S3-compatible in
   production (Phase 6).
2. **Session/auth strategy** - server-side sessions preferred (revocable);
   GitHub tokens never in browser storage (Phase 3).
3. **Celery topology** - one queue vs queues per task class (Phase 11).
4. **LLM provider adapter** - optional; deterministic engine authoritative
   (Phase 10+).
5. **Retention defaults** - confirm before enabling deletion jobs (Phase 6).

## Next implementation task

**Phase 3 - authentication & authorization**:

1. Session model (server-side sessions, hashed session token, expiry,
   revocation) and migration.
2. GitHub OAuth login flow with cryptographic `state` (PKCE where supported),
   callback validation, single-use codes.
3. `HttpOnly`/`Secure`/`SameSite` session cookie, rotation on login, logout
   revokes server-side.
4. Authorization dependencies: current user, organisation membership,
   role checks (`owner`, `admin`, `developer`, `viewer`); ownership-scoped
   object queries returning `404` for cross-tenant access.
5. Tests: auth bypass, IDOR/cross-tenant, role permissions, session expiry,
   CSRF/state validation, mass assignment.
