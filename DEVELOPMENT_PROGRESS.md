# Development progress

Last updated: 2026-12-22

## Phase status

| Phase | Scope | Status |
|---|---|---|
| 0 | Repository & environment audit | **Complete** |
| 1 | Backend foundation (config, DB, Alembic, health, tests) | **Complete** |
| 2 | Database design, models, migrations, tenant-scoped queries | **Complete** |
| 3 | Authentication & authorization (OAuth, sessions, RBAC) | **Complete** |
| 4 | GitHub App integration | **Complete** |
| 5 | Webhook ingestion | **Complete** |
| 6 | Workflow & log retrieval, storage, redaction | In progress |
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

## Phase 3 - authentication & authorization (complete)

### Implemented

- `user_sessions` and `oauth_states` tables (migration
  `d7adce4e5962_add_auth_sessions_and_oauth_state.py`).
- GitHub OAuth login: `GET /api/v1/auth/github/login` (state cookie + hashed
  single-use DB row), `GET /api/v1/auth/github/callback` (constant-time state
  check, atomic consume, code exchange, profile fetch, user upsert, personal
  organisation creation on first login, session fixation defence).
- Session management: opaque token in `HttpOnly`/`SameSite=Lax`/`Secure`
  (production) cookie, SHA-256 hash stored, configurable TTL, server-side
  revocation on `POST /api/v1/auth/logout`, rotation on login.
- `GET /api/v1/auth/me` returning user + memberships.
- RBAC roles (`viewer` < `developer` < `admin` < `owner`) in
  `app/security/permissions.py`; dependencies in `app/api/deps.py`.
- Organisation/member endpoints and repository read/update endpoints, all
  tenant-scoped; cross-tenant lookups return `404`.
- Mass-assignment protection: `extra="forbid"` request schemas.
- Injectable GitHub OAuth client (`app/integrations/github_oauth.py`); tests
  use a fake, no network required.

### Tests

`test_auth.py` (18), `test_authorization.py` (24), unit tests for permissions
and tokens (7). Full suite: **116 passed** with `TEST_DATABASE_URL` set.

### Verification

```text
uv run ruff check app tests   -> All checks passed!
uv run mypy app               -> Success: no issues found in 50 source files
uv run pytest                 -> 116 passed (real PostgreSQL test DB)
uv run --with pip-audit pip-audit -> No known vulnerabilities found
uvx bandit -r app             -> no issues
```

### Not done in Phase 3 (tracked)

- CSRF token for browser mutations (SameSite=Lax only) - Phase 12.
- Rate limiting on auth endpoints - Phase 11/15.
- Real GitHub OAuth credentials not configured locally; flow verified with a
  fake client. Setup documented in `docs/security/SECURITY_ARCHITECTURE.md`.

## Phase 4 - GitHub App integration (complete)

### Implemented

- Settings for GitHub App (`GITHUB_APP_ID`, `GITHUB_APP_SLUG`,
  `GITHUB_APP_PRIVATE_KEY` or `GITHUB_APP_PRIVATE_KEY_PATH`, API base URL,
  retries, timeout, token refresh margin, install state TTL) and `SECRET_KEY`
  (required >= 32 chars when OAuth is configured or in production).
- `app/security/crypto.py`: Fernet encryption (key derived from `SECRET_KEY`
  via SHA-256) used to store the GitHub user OAuth token encrypted in
  `user_sessions`; cleared on session revocation. Migration
  `d72dbc5f7c30_add_github_app_linking_columns.py` adds the encrypted token
  column and user/organisation binding on `oauth_states`.
- `app/integrations/github_app.py`: RS256 App JWT (9 min), installation token
  minting with in-process cache and refresh margin, bounded retries with
  exponential backoff, fail-fast on long rate-limit waits, paginated
  installation repositories, user installation listing, JSON/error mapping.
- `app/services/github_app.py`: start install flow (single-use state bound to
  user + organisation), callback validation, GitHub ownership verification via
  `GET /user/installations`, installation/repository upsert, removal of
  deselected repositories, suspended installation handling, unlink.
- Endpoints:
  - `POST /api/v1/organizations/{org}/github/installations/start` (admin)
  - `GET /api/v1/organizations/{org}/github/installations` (viewer)
  - `POST /api/v1/organizations/{org}/github/installations/{id}/sync` (admin)
  - `DELETE /api/v1/organizations/{org}/github/installations/{id}` (owner)
  - `GET /api/v1/github/install/callback` (authenticated session + state cookie)
- Responses never include tokens or private keys; OpenAPI scan test enforces
  it. `httpx` moved to runtime dependencies; `cryptography` upgraded to 50.0.2
  after `pip-audit` flagged advisories in 46.0.7 and 49.0.0.

### Tests

- `test_github_app.py` (28 integration tests): RBAC, cross-tenant 404s, state
  binding/replay/expiry, ownership check, duplicate-link 409, suspended
  installations, sync preserves `monitoring_enabled`, deselected repo removal,
  unlink cascade, no token leakage.
- `test_github_app_client.py` (14), `test_github_oauth_client.py` (9),
  `test_crypto.py` (5), `test_openapi_safety.py` (3), config tests (4 new).
- Full suite: **180 passed** with `TEST_DATABASE_URL` set.

### Verification

```text
uv run ruff check app tests   -> All checks passed!
uv run mypy app               -> Success: no issues found in 56 source files
uv run pytest                 -> 180 passed (real PostgreSQL test DB)
uv run --with pip-audit pip-audit -> No known vulnerabilities found
uvx bandit -r app             -> No issues identified
alembic downgrade -1 / upgrade head / check (test DB) -> reversible, in sync
```

### Not done in Phase 4 (tracked)

- Real GitHub App credentials are not configured locally; the flow is verified
  with fakes and mocked HTTP transports. Setup is documented in `.env.example`
  and `docs/security/SECURITY_ARCHITECTURE.md`.
- Webhook events (installation created/deleted, repository changes) arrive in
  Phase 5; today sync is pull-based.
- Unlinking does not actively revoke the GitHub-side installation token; the
  cached token expires with GitHub's TTL. Local cache is process-memory only.

## Phase 5 - GitHub webhook ingestion (complete)

### Implemented

- Settings: `GITHUB_WEBHOOK_SECRET` (`SecretStr`), `WEBHOOK_MAX_BODY_BYTES`
  (default 1,000,000); `webhook_configured` property; production validation
  requires the webhook secret when the GitHub App is configured.
- `app/security/webhooks.py`: HMAC-SHA256 over exact raw bytes
  (`X-Hub-Signature-256`), constant-time comparison, header length cap,
  malformed/non-ASCII/empty-secret rejection.
- `app/api/v1/webhooks.py`: `POST /api/v1/webhooks/github`
  - fails closed with `503 webhook_not_configured` when secret is unset;
  - enforces `WEBHOOK_MAX_BODY_BYTES` (`413`) in addition to global body limit;
  - verifies signature before trusting any header/body (`401 invalid_signature`);
  - validates content type (`415`), delivery/event header formats (`400`), JSON
    object body (`400`), rejecting `NaN`/`Infinity` and excessive nesting;
  - no secret, signature or payload logged.
- `app/schemas/webhooks.py`: strict subset Pydantic models for GitHub payloads
  (`extra="ignore"`, required fields validated; validation errors report field
  locations only, never values).
- `app/services/webhooks.py`:
  - `webhook_deliveries` insert-first idempotency by unique `delivery_id`;
    duplicate returns `200 {"status": "duplicate"}` without re-applying;
  - delivery row and domain changes share one transaction; unexpected errors
    roll back the delivery row for GitHub retry; malformed payloads recorded
    `failed` and acknowledged `202`;
  - `installation` (`created`/`suspend`/`unsuspend`/`deleted`) updates or
    deletes local installation (cascade); unknown installation ignored;
  - `installation_repositories` (`added`/`removed`) upserts/deletes repository
    metadata and preserves `monitoring_enabled`;
  - `workflow_run` upserts run attempt metadata (status, conclusion, actor,
    branch, SHA, timestamps, duration);
  - `workflow_job` upserts jobs and steps, creating a placeholder run if needed;
  - repository must belong to the payload's installation (cross-installation
    mismatch ignored); unknown events recorded `ignored`; `ping` recorded
    `processed`.
- No migration needed: tables/constraints already existed from Phase 2.

### Tests

- `tests/unit/test_webhook_signature.py` (7): valid, exact-body binding, wrong
  secret, missing/malformed, non-ASCII, oversized header, empty secret.
- `tests/integration/test_webhooks.py` (34 test functions / 39 cases with
  parametrisation): signature/body tampering,
  fail-closed unconfigured secret, content type/header/JSON validation, NaN
  rejection, body cap, duplicate idempotency, no secret/signature logging,
  installation lifecycle events, repository add/update/remove with
  `monitoring_enabled` preservation, run/job/step ingestion and updates,
  attempt separation, cross-installation mismatch rejection, malformed payload
  recording.
- `tests/unit/test_config.py`: `webhook_configured` and production webhook
  secret requirement.
- Full suite: **228 passed** with `TEST_DATABASE_URL` set.

### Verification

```text
uv run ruff check app tests   -> All checks passed!
uv run mypy app               -> Success: no issues found in 60 source files
uv run pytest                 -> 228 passed (real PostgreSQL test DB)
uv run --with pip-audit pip-audit -> No known vulnerabilities found
uvx bandit -q -r app          -> no issues
```

### Not done in Phase 5 (tracked)

- Investigation enqueueing on failed `workflow_run` events waits for
  Celery/Redis in Phase 11; today run/job metadata is stored synchronously.
- Webhook handling is synchronous in the request; burst buffering moves to the
  queue in Phase 11.
- Rate limiting on the unauthenticated webhook endpoint is **Planned**
  (Phase 11/15); current bounds are HMAC verification, 1 MB body cap and the
  unique delivery constraint.
- Workflow metadata is ingested for all installation repositories; Phase 11
  will enqueue investigations only for `monitoring_enabled` repositories.
- Payloads of ignored events are stored verbatim in `webhook_deliveries` until
  retention jobs exist.

## Security integration

### Threat model

`docs/security/THREAT_MODEL.md`: 22 threats, 9 trust boundaries, risk register.
Implemented controls: T01 (forged webhook), T02 (login CSRF/state), T03
(session security), T04 (webhook replay), T05 (mass assignment), T08 (secret
leakage via logs/errors), T11 (tokens never exposed), T12 (health payload
disclosure), T16 (SQL injection by construction), T22 (installation
hijacking); T09 partial (org/repo done); T15 partial (body caps + webhook HMAC;
rate limiting planned Phase 11/15).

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
| No rate limiting | Not publicly exposed | Phase 11/15 |
| Webhook processing is synchronous | Acceptable at current volume; queue arrives with Celery | Phase 11 |
| Installation token cache is per process | One token per worker; acceptable single process | Phase 11/17 |
| Log storage backend not chosen | Needed only when fetching logs | Phase 6 |

## Outstanding decisions

1. **Log storage backend** - local filesystem for development, S3-compatible in
   production (Phase 6).
2. **Session/auth strategy** - **decided**: server-side opaque sessions
   (revocable, hashed at rest) + GitHub OAuth; GitHub user tokens encrypted at
   rest, never in browser storage.
3. **Celery topology** - one queue vs queues per task class (Phase 11).
4. **LLM provider adapter** - optional; deterministic engine authoritative
   (Phase 10+).
5. **Retention defaults** - confirm before enabling deletion jobs (Phase 6).

## Next implementation task

**Phase 6 - Workflow and log retrieval, storage and redaction**:

1. Decide and implement the log storage backend (local filesystem abstraction
   for development, S3-compatible in production); raw logs never in PostgreSQL,
   only `workflow_logs` metadata with storage key, size, SHA-256, redaction
   version and expiry.
2. GitHub App client: fetch workflow runs/jobs/steps for a repository
   (paginated, bounded), download job logs with bounded size/streaming and
   retry/rate-limit handling; installation token stays server-side.
3. Redaction module: redact known secret formats (GitHub tokens, AWS keys,
   Slack tokens, private-key blocks, `Authorization:` headers, `*_PASSWORD=`),
   strip ANSI/control sequences, record `redaction_version`; redact before
   storage; document pattern-based limitations.
4. API endpoints (tenant-scoped RBAC) to list workflow runs/jobs and fetch
   stored/redacted log metadata/content with size caps and no raw storage keys.
5. Tests: redaction fixtures with secret shapes, ANSI stripping, oversized log
   rejection, storage abstraction, cross-tenant 404s, GitHub client pagination
   and errors. Update threat model T06/T10/T13/T14 and progress docs.
