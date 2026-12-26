# Development progress

Last updated: 2026-12-26

## Phase status

| Phase | Scope | Status |
|---|---|---|
| 0 | Repository & environment audit | **Complete** |
| 1 | Backend foundation (config, DB, Alembic, health, tests) | **Complete** |
| 2 | Database design, models, migrations, tenant-scoped queries | **Complete** |
| 3 | Authentication & authorization (OAuth, sessions, RBAC) | **Complete** |
| 4 | GitHub App integration | **Complete** |
| 5 | Webhook ingestion | **Complete** |
| 6 | Workflow & log retrieval, storage, redaction | **Complete** |
| 7 | Log normalization & parsing | **Complete** |
| 8 | Failure classification | **Complete** |
| 9 | Historical comparison | **Complete** |
| 10 | Evidence & root-cause hypotheses | **Complete** |
| 11 | Investigation orchestration (Celery/Redis) | **Complete** |
| 12 | Frontend application | **Complete** |
| 13 | API design & documentation | **Complete** |
| 14 | Testing & quality engineering | **Complete** |
| 15 | Security hardening | **Complete** (continuous) |
| 16 | Observability & reliability | **Complete** |
| 17 | Dockerization & deployment | **Complete** |
| 18 | CI/CD | **Complete** |
| 19 | Final integration & validation | **Complete** |
| 20 | Documentation & repository quality | **Complete** |
| 21 | Git & GitHub management | **Complete** |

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
| Project path | `~/ci-failure-investigator` (independent repo) |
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

## Phase 6 - workflow and log retrieval, storage and redaction (complete)

### Implemented

- Settings: `LOG_STORAGE_BACKEND` (`local`/`s3`), `LOG_STORAGE_LOCAL_ROOT`,
  `LOG_MAX_BYTES` (20 MB), `LOG_MAX_LINES` (200k), `LOG_RESPONSE_MAX_BYTES`
  (1 MB), `LOG_RETENTION_DAYS` (30), `LOG_FETCH_MAX_JOBS_PER_RUN` (10),
  `LOG_SYNC_MAX_RUNS` (20), and optional `LOG_S3_*` (bucket required for `s3`,
  HTTPS-or-loopback endpoint, `SecretStr` credentials, SSE AES256 default).
  Added optional dependency extra `s3` (`boto3`), lazily imported.
- `app/security/redaction.py` (`REDACTION_VERSION = "1"`):
  - strips ANSI CSI/OSC sequences, C0/DEL control bytes (except `\n`/`\t`),
    normalises `\r\n`/`\r`, removes bidi and zero-width characters;
  - redacts GitHub classic/fine-grained/installation tokens, AWS access keys,
    Slack/Stripe/Google/npm/PyPI tokens, JWTs, private-key blocks,
    `Authorization:`/`Bearer`, credential assignments (`*_PASSWORD=`,
    `*_TOKEN=`, `*_SECRET=`, `*_API_KEY=`, ...), URL userinfo and Docker
    `auth` fields; idempotent placeholders;
  - optional line-limit truncation with marker and `truncated` flag.
- `app/storage/logs.py`: `LogStorage` protocol; `LocalLogStorage` (validated
  server-generated keys, root resolution, traversal/symlink-escape rejection,
  atomic `0600` temp file + `fsync` + rename); `S3LogStorage` (prefix, SSE
  AES256 default, body close, fake-client tested); `build_log_storage`.
- `app/integrations/github_app.py`: bounded `list_workflow_runs`,
  `list_run_jobs` (attempt-scoped), and `download_job_log` (streaming byte cap,
  retry/rate-limit handling, redirect followed **without** the Authorization
  header, HTTPS-only redirect). Existing repository pagination now maps GitHub
  `404` to `NotFoundError` and supports bounded item limits.
- `app/services/workflow_ingestion.py`: shared idempotent upsert helpers for
  runs/jobs/steps, reused by webhooks and pull sync.
- `app/services/workflow_logs.py`: `sync_repository_runs`,
  `fetch_job_log`, `fetch_run_logs` (failed completed jobs, per-job failure
  isolation), `read_job_log` (expiry `410`, response byte cap), and
  `purge_expired_logs` (storage delete failure keeps row for retry).
  Suspended installations return `409`. Oversized/truncated downloads raise
  `413 log_too_large` and store nothing.
- `app/repositories/workflows.py` + `app/api/v1/workflows.py`:
  - `GET /repositories/{id}/runs` (bounded, optional `conclusion`),
  - `GET /repositories/{id}/runs/{run_id}` (jobs/steps/log metadata),
  - `GET /repositories/{id}/jobs/{job_id}/log` (redacted JSON content),
  - `POST /repositories/{id}/runs/sync` (developer),
  - `POST /repositories/{id}/runs/{run_id}/logs` (developer, `force`),
  - `POST /repositories/{id}/jobs/{job_id}/log` (developer, `force`).
  Cross-tenant repository/run/job lookups return `404`; `storage_key` is never
  returned; raw logs never enter PostgreSQL.
- No migration needed: `workflow_logs` already existed from Phase 2.

### Tests

- `tests/unit/test_redaction.py` (8): ten token shapes, private-key block,
  assignments/headers/URLs/Docker auth, idempotence, ANSI/OSC/control/bidi
  stripping, line truncation, benign text.
- `tests/unit/test_log_storage.py` (10): local round-trip/`0600`, traversal and
  symlink escape, missing file, key validation, S3 prefix/SSE/body close,
  failure mapping, backend config validation.
- `tests/unit/test_github_app_client.py` (10 new): run/job listing and bounds,
  `404` mapping, redirect without token forwarding, download truncation,
  non-HTTPS redirect rejection, retry.
- `tests/integration/test_workflows_api.py` (21): auth/RBAC, cross-tenant
  `404`s, run sync/attempt filtering/malformed payload/suspended installation,
  redaction before storage and on read, idempotent/forced fetch, oversized
  rejection with no artifact, failed-job selection and failure counting,
  expired log `410`, response cap, line limit, retention purge.
- Full suite: **277 passed** with `TEST_DATABASE_URL` set.

### Verification

```text
uv run ruff format app tests  -> 6 files reformatted (then clean)
uv run ruff check app tests   -> All checks passed!
uv run mypy app               -> Success: no issues found in 68 source files
uv run pytest                 -> 277 passed (real PostgreSQL test DB)
uv run --with pip-audit pip-audit -> No known vulnerabilities found
uvx bandit -r app             -> 0 issues, 0 files skipped
```

### Not done in Phase 6 (tracked)

- Real GitHub App credentials are not configured; retrieval is verified with
  fakes and in-memory HTTP transports.
- Live S3/MinIO verification is pending (adapter tested with a fake client);
  container/deployment wiring arrives in Phase 17.
- Expired-log purge exists as a service function but is not scheduled until
  Celery/Redis workers arrive in Phase 11.
- Redaction is pattern-based and best-effort; unknown/bespoke secret formats can
  be missed (documented in threat model T10). Log parsing/normalisation is
  Phase 7; safe frontend rendering is Phase 12.

## Phase 7 - log normalization and parsing (complete)

### Implemented

- `app/parsing/logs.py` (pure, deterministic, no LLM, no execution of log text):
  - `parse_log(text, max_lines, max_line_chars, max_signals) -> ParsedLog`.
  - normalises GitHub timestamp prefixes (`...Z`, up to 9 fractional digits) to
    UTC timestamps attached to signals; strips a leading BOM.
  - recognises GitHub Actions markers `group`, `endgroup`, `error`, `warning`,
    `notice`, `command`, `debug`, `section`, `add-mask`; nested group sections
    are tracked with a bounded stack and signals carry their section. The
    `add-mask` payload is replaced with `[masked]` and never parsed or echoed.
  - extracts line-anchored signals with bounded excerpts (300 chars):
    `error_marker`, `test_failure`, `build_error`, `python_exception`,
    `stack_trace`, `dependency_error`, `timeout`, `out_of_memory`,
    `network_error`, `auth_error`, `command_error`, `cancelled`, `error_line`,
    `exit_code` (non-zero; exit code 137 also emits `out_of_memory`).
  - counts `##[error]`/`##[warning]` markers, collects unique non-zero exit
    codes and `first_signal_line`.
  - bounds: `LOG_PARSE_MAX_LINE_CHARS` (default 16,384; longer lines marked
    `[line truncated]`), `LOG_MAX_LINES`, signal cap 500, sections cap 1,000,
    section stack depth 64; truncation flags are returned in `ParsedLog`.
  - regular expressions are linear-time over a bounded line (no nested
    quantifiers); input is expected to be the redacted artifact.
- `app/services/workflow_logs.py`: `parse_stored_log` loads the stored redacted
  artifact, enforces expiry (`410 log_expired`) and delegates to `parse_log`
  with configured bounds. Parsing is on demand; no new table/migration.
- `app/api/v1/workflows.py`:
  `GET /repositories/{id}/jobs/{job_id}/log/analysis` (viewer role, tenant
  scoped, `404` for missing job/log, `410` for expired log) returns
  `ParsedLogOut` (line count, truncation flags, sections, marker counts, exit
  codes, first signal line, signals with line number, timestamp, section,
  excerpt, kind and optional exit code). No storage key is returned.
- `LOG_PARSE_MAX_LINE_CHARS` setting added to config, `.env.example` and README.

### Tests

- `tests/unit/test_log_parser.py` (32 cases): timestamp/marker/section
  normalisation, nested sections, pytest failure fixture, traceback/stack
  frames, 20 parametrised signal patterns, exit code 137/OOM, zero exit code,
  `add-mask` payload isolation, line limit, long-line truncation, signal cap
  (counts still scanned), empty/benign logs, invalid bounds.
- `tests/integration/test_workflows_api.py` (3 new): structured analysis
  response and RBAC (viewer read, developer fetch), auth/tenant scoping `404`,
  expired log `410`.
- Full suite: **312 passed** with `TEST_DATABASE_URL` set.

### Verification

```text
uv run ruff format --check app tests -> 99 files already formatted
uv run ruff check app tests          -> All checks passed!
uv run mypy app                      -> Success: no issues found in 70 source files
uv run pytest                        -> 312 passed (real PostgreSQL test DB)
uv run --with pip-audit pip-audit    -> No known vulnerabilities found
uvx bandit -r app                    -> 0 issues, 0 files skipped
```

### Not done in Phase 7 (tracked)

- Parsed signals are not persisted; Phase 8 will classify failures and Phase 10
  will store evidence with line references.
- Signal extraction is heuristic and intentionally conservative; classification
  precedence/confidence arrives in Phase 8.
- No LLM is used or required; optional LLM explanation remains Phase 10+.

## Phase 8 - failure classification (complete)

### Implemented

- `app/analysis/classification.py` (pure, deterministic, no LLM):
  - `classify_failure(jobs, run_conclusion=...) -> ClassificationResult` maps
    parsed signals and run/job conclusions to `FailureCategory` values with
    confidence, stable `rule_id`, deterministic explanation and line-anchored
    evidence objects (excerpts kept for Phase 10; explanations never echo
    untrusted excerpts).
  - Categories and rules: `dependency_installation`, `compilation` (compiler
    diagnostics such as TS/Rust/C/C++/`compilation failed`), `unit_test`,
    `integration_test` (integration/E2E markers in excerpt, section or job
    name), `linting` (new parser `lint_error` signals for flake8/ruff/eslint/
    mypy/pylint/prettier/stylelint patterns), `build_configuration` (Docker/
    make/npm build tooling, workflow startup failure), `environment_configuration`
    (`command not found`, missing file/env, permission denied, exec format),
    `network`, `authentication`, `resource_exhaustion` (OOM and exit code 137),
    `timeout`, `unknown`.
  - Precedence: confidence desc, then fixed category priority, then category
    name; at most 5 classifications. Base confidence per rule plus capped
    corroboration bonuses (distinct kinds + occurrences), never above 0.95.
  - Generic evidence only (`##[error]`, bare error line, non-zero exit code),
    cancellation, exception-only logs, missing logs and signal-less logs return
    `unknown` with low confidence and explicit rule ids; no cause is invented.
  - Metadata conclusions contribute observations (`timed_out` -> timeout,
    `startup_failure` -> build configuration, `cancelled` -> unknown/cancelled)
    even when no log was stored. Truncated logs/signal caps add limitations to
    the report summary.
  - Same-line `lint_error`/`dependency_error` suppresses duplicate generic
    `build_error` classification.
- `app/repositories/investigations.py`: run-scoped job/report lookups with
  eager classification loading (`populate_existing`).
- `app/services/investigations.py`:
  - `classify_run` parses each job's stored redacted log (expired logs are
    skipped and noted), runs the classifier, and persists:
    `investigation_jobs` (status running -> completed, attempt increment,
    timestamps, cleared error fields), `investigation_reports` (summary,
    primary category, overall confidence, `engine_version="1"`,
    `generated_at`), and ranked `failure_classifications` (`is_primary` on the
    first, `Numeric(4,3)` confidence).
  - Idempotent: an existing report from the current engine version is returned
    unless `force=true`; forced reclassification replaces classifications and
    increments the job attempt.
  - No schema migration needed: the investigation tables already existed from
    Phase 2.
- `app/api/v1/investigations.py` + router wiring:
  - `POST /repositories/{id}/runs/{run_id}/investigation` (developer role,
    optional `force`) classifies synchronously and returns the report.
  - `GET /repositories/{id}/runs/{run_id}/investigation` (viewer role) returns
    the persisted report/classifications or `404`.
  - Tenant scoping via `require_repository_role` + repository-scoped run
    lookup; cross-tenant ids return `404`; responses contain no storage keys or
    raw log content.
- Parser adjustment: `FAILED` test-failure matching anchored to line start so
  `BUILD FAILED` is a build error, not a test failure; added `lint_error`
  patterns.

### Tests

- `tests/unit/test_classification.py` (26 cases): every failure category,
  deterministic results, unknown/generic/cancelled/exception-only/no-log cases,
  precedence (timeout/OOM over test failure), same-line lint/dependency
  suppression, integration detection via job name/section, multi-job confidence
  aggregation, sort order, metadata conclusions, truncation limitations,
  explanations not echoing excerpts, confidence bounds.
- `tests/unit/test_log_parser.py` (3 new): flake8/ruff/eslint lint signal
  patterns.
- `tests/integration/test_investigations_api.py` (6): unknown report
  persistence and idempotent/forced classification, stored-log classification
  and no raw excerpt/storage-key exposure, auth/RBAC/tenant `404`s, timeout
  metadata without logs, expired log skip, forced reclassification replacing
  rows.
- Full suite: **355 passed** with `TEST_DATABASE_URL` set.

### Verification

```text
uv run ruff format --check app tests -> 107 files already formatted
uv run ruff check app tests          -> All checks passed!
uv run mypy app                      -> Success: no issues found in 76 source files
uv run pytest                        -> 355 passed (real PostgreSQL test DB)
uv run --with pip-audit pip-audit    -> No known vulnerabilities found
uvx bandit -r app                    -> 0 issues, 0 files skipped
```

### Not done in Phase 8 (tracked)

- Historical comparison (Phase 9), evidence items and root-cause hypotheses
  (Phase 10) are not persisted yet; classifications currently carry evidence
  objects in memory only.
- Investigation execution is synchronous on the request; Celery/Redis workers
  and webhook-triggered enqueueing arrive in Phase 11.
- Classifier rules are heuristic and conservative; no LLM is used or required.

## Phase 9 - historical comparison (complete)

### Implemented

- `app/analysis/comparison.py` (pure, deterministic, no LLM, no log text):
  - `RunSnapshot` / `JobSnapshot` and `compare_runs(target, baseline,
    comparison_type, limitations=...) -> ComparisonPlan`.
  - Detects conclusion changes, newly failing/passing jobs, added/removed jobs,
    failed steps per job, duration delta/ratio with a `>= 1.5x` anomaly flag
    (ratio omitted when the baseline duration is zero), and new/resolved/shared
    failure signal kinds with counts.
  - Details contain counts, job/step names, conclusions, durations and signal
    kinds only; log excerpts and raw log content never enter comparison details
    or summaries. Long job lists in summaries are capped at 20 names.
  - `no_baseline_plan()` produces an explicit skipped comparison
    (`details={"baseline_available": false}`) instead of inventing a baseline.
- `app/services/comparisons.py`:
  - Baseline selection is deterministic and repository/workflow scoped:
    `previous_success` = most recent earlier completed successful run of the
    same workflow (any branch); `previous_failure` = most recent earlier
    completed failed run; `same_branch_success` = most recent earlier successful
    run on the target branch, only when it differs from `previous_success`.
    "Earlier" is `(created_at, github_run_id)` ordering with the target run
    excluded; other repositories/tenants are never considered.
  - Runs missing a workflow id/name or conclusion are not used as baselines.
  - Bounded work: at most 50 jobs per run, at most 20 baseline job logs parsed
    per baseline (stored redacted logs only), one baseline per comparison type.
  - Expired, unreadable, missing and truncated baseline logs, capped log counts
    and missing/truncated target logs are recorded as limitations rather than
    failing the investigation.
- `app/services/investigations.py`: `classify_run` now builds comparison plans
  from the same parsed observations and persists `historical_comparisons` rows
  (type, baseline run FK, summary, JSONB details, limitations) inside the same
  transaction as the report/classifications; forced reclassification deletes
  and replaces comparisons. Report summary notes how many earlier runs were
  compared or that no baseline was available.
- `app/repositories/workflows.py`: `list_jobs_for_run_with_steps` (ordered,
  bounded, eager steps + log). `app/repositories/investigations.py` eager-loads
  comparisons with the report.
- API: `GET/POST /repositories/{id}/runs/{run_id}/investigation` responses now
  include `comparisons` ordered by type (`previous_success`,
  `previous_failure`, `same_branch_success`), tenant scoped with the existing
  viewer/developer RBAC. No schema migration needed (`historical_comparisons`
  existed from Phase 2).

### Tests

- `tests/unit/test_comparison.py` (7): identical runs, previous-success deltas
  and duration anomaly, recovered/added/removed jobs and resolved signals,
  zero-duration baseline, limitations appended to summary, bounded summary job
  lists, explicit no-baseline plan, deterministic equality.
- `tests/integration/test_comparisons_api.py` (6): all three comparison types
  with baseline selection/ordering and tenant isolation, log excerpts/storage
  keys not exposed, persisted rows + forced rerun replacement, same-branch
  dedup when equal to previous success, no-baseline comparison, baseline
  without logs limitation, expired baseline log skipped with limitation.
- Full suite: **368 passed** with `TEST_DATABASE_URL` set.

### Verification

```text
uv run ruff format --check app tests -> 111 files already formatted
uv run ruff check app tests          -> All checks passed!
uv run mypy app                      -> Success: no issues found in 78 source files
uv run pytest                        -> 368 passed (real PostgreSQL test DB)
uv run --with pip-audit pip-audit    -> No known vulnerabilities found
uvx bandit -r app                    -> 0 issues, 0 files skipped
```

### Not done in Phase 9 (tracked)

- Comparison currently reads/parses baseline logs synchronously inside the
  request; Phase 11 moves this to Celery workers.
- Evidence items and root-cause hypotheses are still not persisted (Phase 10);
  classifications carry in-memory evidence anchors only.
- No log-similarity scoring beyond failure signal-kind deltas; comparisons are
  metadata/signal based and deterministic.

## Phase 10 - evidence and root-cause hypotheses (complete)

### Implemented

- `app/analysis/hypotheses.py` (pure, deterministic, no LLM):
  - `build_investigation_narrative(result, comparisons=..., failed_steps=...,
    limitations=...) -> InvestigationNarrative` produces bounded
    `EvidenceDraft`s and ranked `HypothesisDraft`s with explicit
    `(evidence_key, relationship)` links.
  - Evidence sources/types: redacted log excerpts from classification evidence
    (`log` / `error_message` or `stack_trace`, with line numbers and job id),
    metadata conclusions (`metadata` / `other` for timeout, startup failure,
    cancellation), failed workflow steps (`metadata` / `failed_step` with job
    and step ids, relevance 0.5) and duration anomalies from comparisons
    (`comparison` / `duration_anomaly`, relevance 0.6).
  - Evidence messages are stripped of control characters and capped at 500
    chars; duplicates are merged (highest relevance wins) and ordering is
    deterministic by relevance/source/job/line/type/message.
  - Bounds: at most 25 evidence items per classification, 20 failed-step items,
    100 evidence items per report, 5 hypotheses (mirrors classifier cap).
  - Hypotheses mirror the ranked classifications: deterministic category
    template + classifier explanation, confidence, category-specific
    recommended next step, and uncertainty note built from classification/
    investigation limitations (missing logs, expired logs, truncation, signal
    caps) plus low/moderate confidence wording.
  - The `unknown` hypothesis is explicit ("No deterministic root cause could
    be established...") with a collect-logs next step and never invents a
    cause. Descriptions/recommendations never echo log excerpts; excerpts live
    only in evidence messages, which come from already-redacted stored logs.
  - Links: each hypothesis supports its own classification evidence; non-primary
    categories never link unrelated log evidence; failed steps link only to
    hypotheses whose evidence references the same job; comparison duration
    anomalies link only to timeout/resource-exhaustion hypotheses; the
    `unknown` hypothesis links all evidence. Current deterministic rules emit
    `supports` links only (schema supports `contradicts` for future rules).
- `app/services/investigations.py`:
  - Observation collection now also records job/log id refs, step id refs and
    failed steps (via new `list_jobs_for_run_with_details`), while keeping the
    Phase 8 observation/classification behaviour.
  - `classify_run` builds and persists `evidence_items`,
    `root_cause_hypotheses` and `hypothesis_evidence` in the same transaction
    as classifications/comparisons. Forced reclassification deletes and
    replaces evidence, hypotheses and links (no stale rows).
  - `workflow_log_id` is stored on log evidence for traceability but is not
    exposed by the API; storage keys are never stored in evidence.
- API/schemas: `GET/POST /repositories/{id}/runs/{run_id}/investigation` now
  returns `evidence` (ordered) and `hypotheses` (rank order, with
  `evidence: [{evidence_id, relationship}]`); no new endpoints or migration
  needed (tables existed from Phase 2). Tenant scoping and viewer/developer
  RBAC unchanged.
- Optional LLM explanation adapter is **not implemented**; the deterministic
  engine is fully functional without it. Any future adapter may only explain
  persisted evidence (redacted, bounded, no tools) and must not alter
  categories/hypotheses/evidence.

### Tests

- `tests/unit/test_hypotheses.py` (14): log/metadata/stack-trace evidence
  mapping, hypothesis templates/next steps/uncertainty notes, honest unknown
  and missing-log cases, metadata timeout/cancelled cases, failed-step
  evidence/links, unknown linking all evidence, duration-anomaly evidence and
  category-targeted links, no-anomaly case, control-char stripping and 500-char
  cap, caps for evidence/failed steps/hypotheses, deterministic equality.
- `tests/integration/test_evidence_api.py` (6): persistence/response of log and
  failed-step evidence with job/step/log id wiring and no storage-key/log-id
  exposure, viewer read vs cross-tenant `404`, forced reclassification replacing
  evidence/hypotheses identifiers and rows, timeout metadata without logs,
  unknown report with metadata link, expired-log skip, startup-failure
  metadata hypothesis.
- Adjusted Phase 8/9 tests: classification explanation/description still never
  echo excerpts, while evidence messages now intentionally expose redacted
  excerpts; comparison output assertions still prove comparisons contain no log
  text.
- Full suite: **388 passed** with `TEST_DATABASE_URL` set.

### Verification

```text
uv run ruff format --check app tests -> 114 files already formatted
uv run ruff check app tests          -> All checks passed!
uv run mypy app                      -> Success: no issues found in 79 source files
uv run pytest                        -> 388 passed (real PostgreSQL test DB)
uv run --with pip-audit pip-audit    -> No known vulnerabilities found
uvx bandit -r app                    -> 0 issues, 0 files skipped
```

### Not done in Phase 10 (tracked)

- No optional LLM explanation adapter; deterministic reports are complete
  without one. Any future adapter must stay opt-in and evidence-bounded.
- Evidence excerpts are persisted in PostgreSQL as bounded redacted text; they
  inherit log sensitivity and retention is tied to report/run lifecycle.
- Investigation execution remains synchronous; Celery/Redis workers and
  webhook-triggered enqueueing arrive in Phase 11.

## Phase 11 - investigation orchestration (Celery + Redis) (complete)

### Implemented

- Dependencies: `celery>=5.4,<6.0` (resolved 5.7.0) and `redis>=5,<7.0`
  (resolved 6.4.0). Redis is a **broker only** (`result_backend=None`,
  `task_ignore_result=True`); PostgreSQL `investigation_jobs` remains the
  source of truth for job state, retries, reports and recovery.
- Settings (`app/core/config.py`) and `.env.example`:
  - `ORCHESTRATION_BACKEND=inline|celery` (default `inline`; production
    requires `celery`), `REDIS_URL` (`SecretStr`, `redis://` or `rediss://`,
    hidden in errors/repr), `CELERY_TASK_QUEUE=investigations`,
    `CELERY_TASK_ALWAYS_EAGER=false` (rejected in production).
  - Retry/timeout/recovery bounds: `INVESTIGATION_MAX_ATTEMPTS` (3),
    `INVESTIGATION_RETRY_BASE_SECONDS` (15),
    `INVESTIGATION_RETRY_MAX_SECONDS` (300),
    `INVESTIGATION_TASK_SOFT_TIME_LIMIT_SECONDS` (120),
    `INVESTIGATION_TASK_TIME_LIMIT_SECONDS` (180),
    `INVESTIGATION_REQUEUE_AFTER_SECONDS` (600),
    `INVESTIGATION_STALE_TIMEOUT_SECONDS` (900),
    `INVESTIGATION_RECOVERY_INTERVAL_SECONDS` (120).
  - Scheduled purge bounds: `LOG_PURGE_INTERVAL_MINUTES` (60),
    `LOG_PURGE_BATCH_SIZE` (100), `LOG_PURGE_MAX_BATCHES` (10).
  - Validation rejects unsafe queue names, invalid Redis URLs/ports/whitespace,
    retry base > max, soft >= hard, stale <= hard, eager in production,
    production without Celery/Redis, and Celery without `REDIS_URL` unless
    eager.
- Migration `8b6f4c2a91d3_add_investigation_failure_count.py` adds
  `investigation_jobs.failure_count`; applied to the main and test databases.
- `app/orchestration/`:
  - `celery_app.py`: explicit per-app task registration (`shared=False`, no
    duplicate task names across app instances), JSON-only serializers/content,
    UTC, `task_acks_late`, `task_reject_on_worker_lost`,
    `worker_prefetch_multiplier=1`, task routes to the configured queue,
    soft/hard time limits and Celery Beat schedules for expired-log purge and
    stale-investigation recovery. Module-level `celery_app` entrypoint for
    `celery -A app.orchestration.celery_app:celery_app worker|beat`.
  - `dispatcher.py`: `TaskDispatcher` protocol, `CeleryTaskDispatcher`
    (`app.tasks[...].apply_async` so eager mode and tests need no broker) and
    `build_task_dispatcher` (returns `None` in inline mode).
  - `tasks.py`: module-level `investigate_run`, `purge_expired_logs` and
    `recover_stale_investigations` tasks with bounded exponential retry
    backoff, safe retry exception (error codes only, never exception text),
    batched purge capped by `LOG_PURGE_MAX_BATCHES`, and recovery that commits
    the recovery plan before re-publishing tasks.
  - `worker.py`: cached per-settings worker context (engine/session factory,
    log storage, settings).
- Durable job lifecycle (`app/services/investigation_jobs.py`):
  - API/webhook creates a `QUEUED` `investigation_jobs` row with a fresh task
    id before publishing; the transaction is committed before publishing.
  - Idempotent enqueue: duplicate requests/webhook deliveries reuse the job;
    completed jobs are not re-run unless `force=True`; failed jobs can be
    re-queued with `retry_failed=True`; forcing while a fresh `RUNNING` job
    exists returns `409`.
  - Publishing failure leaves the job `QUEUED` with `task_id=None` and
    `error_code=queue_unavailable` (generic message; broker details never
    persisted or returned); recovery re-publishes stuck queued jobs.
  - Workers lock the job row (`SELECT ... FOR UPDATE`), skip concurrent/current
    jobs, ignore tasks for missing or final-state jobs (`not_queued`), and
    never let broker redelivery of a completed job re-run it, even with a
    forced task. Only a manual forced synchronous request (`task_id=None`) may
    re-run a completed job.
  - Failures increment `failure_count` and return to `QUEUED` until
    `max_attempts`, then mark `FAILED` with generic `investigation_failed`
    message. Stale `RUNNING` jobs are counted as failed attempts and requeued
    or marked `FAILED` (`stale_timeout`) at the limit; stale `QUEUED` jobs get
    fresh task ids. Exception text, stack traces and broker details are never
    stored or returned.
- Refactored `app/services/investigations.py` to expose `persist_report` while
  keeping synchronous `classify_run` behavior for the manual/inline path.
- API (`app/api/v1/investigations.py`):
  - `POST /api/v1/repositories/{id}/runs/{run_id}/investigation/queue`
    (developer; query `force`, `retry_failed`; `202` with job status;
    `503 orchestration_not_configured` in inline mode; `409` forced while
    running; tenant-scoped `404`).
  - `GET /api/v1/repositories/{id}/runs/{run_id}/investigation/status`
    (viewer; tenant-scoped `404`).
  - `InvestigationJobOut` exposes `id`, `workflow_run_id`, `status`, `attempt`,
    `max_attempts`, `failure_count`, `queued_at`, `started_at`,
    `completed_at`, `error_code`, `error_message`; never `task_id`.
  - Existing synchronous `GET/POST .../investigation` retained for
    manual/inline use.
- Webhooks (`app/services/webhooks.py`, `app/api/v1/webhooks.py`): completed
  `workflow_run` events with a failed conclusion auto-enqueue investigations
  only when Celery is enabled, repository `monitoring_enabled` is true and
  the installation is not suspended. Tasks are published only after the
  webhook transaction commits; broker failure still returns `202 processed`
  and leaves the durable job recoverable.
- Docker Compose adds a password-protected Redis 7 service bound to
  `127.0.0.1:6379` with AOF persistence, healthcheck and named volume.
  `REDIS_PASSWORD` and `REDIS_URL` were added locally to the git-ignored
  `.env`; `.env.example` documents them.

### Tests

- `tests/unit/test_orchestration.py`: Celery config/routes/beat/task
  registration, repeated-app isolation, inline memory broker behavior,
  dispatcher eager execution, invalid task ids, retry backoff/cap/exhaustion,
  purge batching/cap, recovery commit-then-publish ordering, cached worker
  context.
- `tests/integration/test_orchestration_jobs.py`: enqueue idempotency/force/
  retry-failed/running conflict, publish failure and recovery, execution
  completion and duplicate-delivery idempotency, missing run/concurrent skip,
  forged/unqueued task rejection, bounded retries with no exception leakage,
  stale RUNNING/QUEUED recovery, dispatch-failure matching, expired-log purge
  with real storage, recovery task with real DB and fake dispatcher.
- `tests/integration/test_orchestration_api.py`: queue/status happy paths,
  broker failure/retry, auth/RBAC/tenant scope, inline `503`, forced-running
  `409`.
- `tests/integration/test_webhooks.py`: monitored failed-run auto-enqueue,
  delivery idempotency, monitoring/suspension/conclusion filters, broker
  failure behavior.
- `tests/unit/test_config.py`: Redis URL/queue/retry/timeout validation and
  production/eager rules.

### Verification

```text
uv run ruff format --check app tests -> 124 files already formatted
uv run ruff check app tests          -> All checks passed!
uv run mypy app                      -> Success: no issues found in 86 source files
uv run pytest                        -> 451 passed (real PostgreSQL test DB)
uv run --with pip-audit pip-audit    -> No known vulnerabilities found
uvx bandit -q -r app                 -> 0 issues, 0 files skipped
uv run alembic current               -> 8b6f4c2a91d3 (head) on main and cifi_test
uv run alembic check                 -> No new upgrade operations detected.
```

Real broker smoke test (local Redis 7 container, healthy, `PONG`; Celery
worker connected to `redis://:**@127.0.0.1:6379/0`): published a task for a
non-existent run UUID through `CeleryTaskDispatcher`; the worker received and
executed `ci_failure_investigator.investigate_run` in 0.138s and returned
`{'status': 'missing', 'error_code': ''}` (no job/report state created).
Full worker-driven end-to-end investigation execution is covered by eager/fake
dispatcher integration tests; live GitHub credentials remain unavailable, so
end-to-end GitHub auto-enqueue against a real webhook was not run.

### Not done in Phase 11 (tracked)

- Rate limiting (Redis-backed) is not implemented yet; tracked for Phase 15.
- Audit events with actor attribution for investigation transitions remain
  unimplemented (T07 partial).
- Single queue (`investigations`) for all three task classes; per-tenant quotas
  and queue splitting are deferred.
- No dedicated worker/beat containers yet (Phase 17); commands are documented
  for local use.
- Real GitHub OAuth/App credentials and live S3 remain unavailable (fakes/
  injected clients only); full end-to-end webhook -> worker -> report against
  GitHub has not been run.

## Phase 12 - frontend application and CSRF protection (complete)

### Why / what / how

- **Why React + TypeScript + Vite:** the product is an authenticated dashboard
  over an existing versioned API. A static SPA keeps one deployable backend,
  avoids a second server runtime, and gives strict typing against the Pydantic
  wire contracts. React escapes all text by default; avoiding
  `dangerouslySetInnerHTML` removes the easiest stored-XSS path for untrusted CI
  logs. Vite provides a fast dev server with an `/api` + `/health` proxy so
  local development stays same-origin and needs no CORS relaxation.
- **Why a stateless HMAC CSRF token:** `SameSite=Lax` alone is browser
  defence-in-depth, not an application control. Deriving
  `HMAC-SHA256(SECRET_KEY, "csrf:" + session_cookie)` binds the token to the
  exact server-side session without a new table or cleanup job. The token is
  returned only in the `X-CSRF-Token` response header of an authenticated
  `GET /api/v1/auth/csrf` (`Cache-Control: no-store`) and kept in frontend
  module memory, never browser storage. Alternatives (double-submit cookie,
  server-side token table, bearer token in `localStorage`) were rejected in
  `docs/adr/0005-frontend-and-csrf.md`.
- **Security principle:** the UI only disables or hides controls by role; the
  backend remains authoritative and tenant-scoped. External URLs are
  allowlisted by host/protocol, and logs/evidence are displayed in `<pre>` as
  React text nodes. No GitHub tokens, session cookies or CSRF tokens are
  exposed to page scripts or storage.

### Backend changes

- `app/security/csrf.py`: `derive_csrf_token` and constant-time
  `csrf_tokens_match`.
- `app/api/middleware.py`: `CSRFMiddleware` checks unsafe methods carrying a
  session cookie for a matching `X-CSRF-Token` header and returns
  `403 csrf_failed` with the standard error envelope. Safe methods and
  requests without a session cookie pass through (auth dependencies still
  return `401`); `POST /api/v1/webhooks/github` is exempt because it uses
  HMAC-SHA256 over the raw body. Middleware order is now RequestID ->
  SecurityHeaders -> CORS -> CSRF -> BodySizeLimit -> app so CORS headers cover
  CSRF errors.
- `app/api/v1/auth.py`: authenticated `GET /api/v1/auth/csrf` returns `204`
  with `X-CSRF-Token` and `Cache-Control: no-store`.
- CORS exposes `X-CSRF-Token` and allows it in request headers for explicitly
  configured origins (wildcards still rejected at startup).
- Integration tests in `tests/integration/test_auth.py`: token issuance only
  for authenticated sessions, missing/wrong token rejected, safe GET allowed,
  valid token accepted, webhook exemption with a stale cookie. Existing
  integration fixtures now obtain and send the CSRF header.

### Frontend (`frontend/`)

- Stack: React 19.3.1, React Router 7.18.8, Vite 8.4.5, TypeScript 6.0.3,
  Vitest 5.1.2 + Testing Library + jsdom, ESLint 10 + typescript-eslint. Custom
  responsive CSS with system fonts and no CDN/UI framework dependency.
- `src/api/types.ts` mirrors the backend schemas; `src/api/client.ts` is a
  typed fetch client with `credentials: "include"`, memory-only CSRF header,
  one refresh/retry on `csrf_failed`, standard error-envelope parsing and a
  `cifi:unauthorized` event on `401`.
- `src/auth/AuthProvider.tsx` loads `/auth/me`, primes `/auth/csrf`, handles
  logout and clears identity/csrf on unauthorized events.
- Pages: login, repositories (monitoring toggle, role gating), repository runs
  (conclusion filter, GitHub sync), run detail (jobs/steps, redacted log
  viewer, deterministic parsed signal analysis, investigation status polling
  every 3s while active, manual queue/retry with automatic inline fallback on
  `503 orchestration_not_configured`, report with classifications, historical
  comparisons, evidence and ranked hypotheses with linked evidence and
  uncertainty), GitHub integration (install/sync/unlink, confirm-before-unlink)
  and members (role changes/removal for permitted roles).
- Safe rendering helpers (`src/components/InvestigationReportView.tsx`,
  `JobLogPanel.tsx`, `src/lib/security.ts`): no `dangerouslySetInnerHTML`;
  GitHub/avatar/install URL allowlists; role hierarchy mirrors backend
  (`viewer < developer < admin < owner`).
- Dev proxy (`vite.config.ts`) forwards `/api` and `/health` to
  `http://127.0.0.1:8000`. `VITE_API_BASE_URL` is optional for separate-origin
  deployments. `frontend/.env.example` and `frontend/README.md` document setup
  and security properties.
- Tests (`src/api/client.test.ts`, `src/lib/security.test.ts`,
  `src/App.test.tsx`): CSRF header on unsafe requests only, 403 refresh/retry,
  error parsing, logout clear/no storage, URL allowlists, unauthenticated
  login entry, monitoring toggle with CSRF header, viewer read-only controls,
  queue-to-inline fallback, escaped `<script>` in evidence/log output, signal
  analysis, stored log viewing and viewer report view.

### Verification (actually run)

```text
backend:
  uv run ruff format app tests           (formatted)
  uv run ruff check app tests            All checks passed!
  uv run mypy app                        Success: no issues found in 87 source files
  uv run pytest                          454 passed, 1 warning in 31.86s
  uv run --with pip-audit pip-audit      No known vulnerabilities found
  uvx bandit -q -r app                   clean (0 issues)

frontend:
  npm run typecheck                      tsc --noEmit clean
  npm run lint                           eslint clean
  npm test                               3 files, 12 tests passed
  npm run build                          vite build succeeded
                                         dist JS 307.36 kB (93.53 kB gzip), CSS 14.85 kB
  npm audit --audit-level=high           found 0 vulnerabilities

local smoke (uvicorn :8000 + vite :5173, real Postgres):
  GET http://localhost:5173/             <title>CI Failure Investigator</title>
  GET http://localhost:5173/health       {"status":"ok",...,"environment":"development"}
  GET http://localhost:5173/health/ready {"status":"ok","checks":{"database":"ok"}}
  GET /api/v1/auth/me via proxy          401 unauthenticated
  PATCH /api/v1/repositories/<uuid>      401 unauthenticated (no cookie)
```

Live GitHub OAuth login was not exercised because no real OAuth/App
credentials are available; OAuth flows remain covered by mocked-transport
integration tests, and CSRF was verified by backend integration tests and
frontend client tests with mocked `fetch`.

### Not done in Phase 12 (tracked)

- Playwright browser E2E tests (Phase 14).
- Static production hosting for `frontend/dist` with a restrictive CSP and
  security headers (Phase 17); the API already sends CSP/security headers.
- Rate limiting (Phase 15), observability (Phase 16), CI/CD (Phase 18).
- Real GitHub OAuth login end-to-end without credentials.
- Frontend tests use a mocked `fetch` boundary; no live backend browser test
  beyond the curl/vite proxy smoke above.

## Phase 13 - API documentation (complete)

### Why / what / how

- **Why a committed OpenAPI snapshot and a hand-written reference:** the live
  `/openapi.json` is already the source of truth for request/response shapes,
  but it does not explain session cookies, the CSRF header flow, role/tenant
  rules, job lifecycle semantics or webhook HMAC requirements. The Markdown
  reference (`docs/api/README.md`) covers those contracts, while the committed
  snapshot (`docs/api/openapi.json`) makes schema changes reviewable in git.
- **Drift prevention instead of documentation-by-hope:** a deterministic
  exporter builds the schema with explicit test settings and placeholder values
  (no database/credentials needed). Unit tests fail if the committed snapshot
  differs from the live application schema, if any OpenAPI path is missing from
  the reference, if operation IDs are duplicated or lack summaries/tags, or if
  redirect endpoints stop documenting `302`.
- **OpenAPI metadata in code:** API description (auth/CSRF/errors), tag
  descriptions, redirect status codes for OAuth and GitHub App callbacks, and
  descriptions for logout, webhook semantics and inline/queued investigations
  live next to the routes so `/docs` and `/openapi.json` are clearer too.

### Implemented

- `docs/api/README.md`: authentication/session/CSRF flow with curl examples,
  role and tenancy matrix, standard error envelope and code/status table,
  limits/defaults, endpoint reference for health, auth, organisations, members,
  repositories, GitHub App, workflow runs/jobs/logs, investigations and
  webhooks, schema examples, durable job lifecycle, webhook response table, and
  end-to-end examples.
- `backend/scripts/export_openapi.py`: deterministic exporter (28 paths);
  `docs/api/openapi.json` OpenAPI 3.1 snapshot committed.
- `backend/app/main.py`: expanded API description and `OPENAPI_TAGS`.
- Route metadata: documented `302` redirects for `/api/v1/auth/github/login`,
  `/api/v1/auth/github/callback` and `/api/v1/github/install/callback`;
  descriptions for logout, webhook signature/headers/idempotency/responses and
  manual/queued investigation paths.
- `backend/tests/unit/test_openapi_docs.py`: snapshot equality, every path
  documented, unique operation IDs with summaries and expected tags, redirect
  endpoints document `302` (not `200`), and required contract topics present.
- README/CHANGELOG/architecture overview/API reference updates; README commands
  for regenerating the snapshot and checking docs drift.
- Corrected the README/API reference queue endpoint documentation to list only
  the actual `force` query parameter (`retry_failed` is internal behavior, not a
  request parameter).

### Verification (actually run)

```text
backend (with .env sourced and TEST_DATABASE_URL -> cifi_test):
  uv run pytest -o addopts="" -q       459 passed, 1 warning in 32.08s
                                        (known Starlette httpx deprecation warning)
  uv run pytest tests/unit/test_openapi_safety.py tests/unit/test_openapi_docs.py
                                        8 passed
  uv run ruff format --check app tests scripts   127 files already formatted
  uv run ruff check app tests scripts   All checks passed!
  uv run mypy app                       Success: no issues found in 87 source files
  uv run alembic check                  No new upgrade operations detected.
  uv run --with pip-audit pip-audit     No known vulnerabilities found
  uvx bandit -q -r app                  clean

frontend (unchanged, re-verified):
  npm run typecheck                     clean
  npm run lint                          clean
  npm test                              3 files, 12 tests passed
  npm run build                         succeeded (45 modules; JS 307.36 kB, CSS 14.85 kB)
  npm audit --audit-level=high          found 0 vulnerabilities
```

### Not done in Phase 13 (tracked)

- No live GitHub API execution of the curl examples (credentials unavailable);
  examples reflect tested routes and schemas.
- Hand-written JSON examples in the reference are not automatically validated
  against Pydantic models; the OpenAPI snapshot and drift/path/tag tests guard
  routes and schemas.
- No separate docs site generator/build; Markdown + live Swagger/ReDoc.
- Rate limiting (Phase 15), observability (Phase 16), deployment (Phase 17),
  Playwright E2E (Phase 14) and CI (Phase 18) remain.

## Phase 14 - Playwright browser E2E (complete)

### Why / what / how

- **Why a real browser suite on top of Vitest:** component tests mock the
  `fetch` boundary; they cannot prove the Vite proxy, cookie handling, CSRF
  middleware, React rendering in Chromium and the real PostgreSQL + Celery
  worker path work together. Playwright exercises the actual browser against a
  real local stack.
- **Isolation without a production bypass:** the runner uses a dedicated
  PostgreSQL database (`cifi_e2e`, suffix `_e2e`/`_test` enforced), an isolated
  Redis queue and dedicated ports. Tests authenticate by setting the ordinary
  `cifi_session` cookie from seeded server-side session tokens written only to
  a gitignored mode-`600` fixture file; there is no token-injection endpoint or
  production auth bypass, and tests never call GitHub.
- **Determinism:** `backend/scripts/seed_e2e.py` creates/migrates/truncates the
  E2E database and seeds an organisation, membership, repository and three runs
  (baseline success, failure with a pre-generated deterministic report and
  stored log, and failure queued for a real worker investigation) using the
  real deterministic engine.
- **Failure diagnostics:** Playwright keeps traces/screenshots under gitignored
  `frontend/test-results/`; service logs stay under gitignored
  `frontend/e2e/.tmp/` on failure and are removed on success.

### Implemented

- `backend/scripts/seed_e2e.py`: isolated E2E database selection/validation,
  schema migration, deterministic fixture seeding (developer and viewer
  sessions, `acme/api`, baseline/report/queued runs, redacted stored log
  containing literal `<script>`/`<img onerror>` markup, pre-existing report
  with classification/evidence/historical comparison), gitignored fixture
  output.
- `frontend/e2e/run-e2e.mjs`: loads project `.env` without printing secrets,
  checks Redis reachability and occupied ports, seeds the database, starts
  uvicorn in Celery mode, a real Celery worker (`--pool=solo` on an isolated
  queue) and Vite, waits for readiness, runs Playwright and terminates every
  child process.
- `frontend/playwright.config.ts`, `frontend/tsconfig.e2e.json` and
  `frontend/e2e/app.spec.ts`: four Chromium specs covering unauthenticated
  redirect to `/login`, developer repository monitoring toggle with the
  memory-only CSRF header, run filtering, report/evidence/comparison/log
  rendering, hostile log markup kept as literal text with no script execution,
  queued investigation completed by the real Celery worker with status polling,
  viewer read-only gating, sign-out, and empty `localStorage`/`sessionStorage`.
- Tooling: `@playwright/test` and `@types/node` dev dependencies, `test:e2e` /
  `test:e2e:headed` scripts, `typecheck` includes the E2E tsconfig, Vitest
  excludes `e2e/**`, ESLint ignores generated E2E artifacts and configures
  Node/browser globals for E2E files, `.gitignore` covers
  `frontend/e2e/.tmp/`, `frontend/test-results/` and
  `frontend/playwright-report/`.

### Verification (actually run)

```text
backend (with .env sourced and TEST_DATABASE_URL -> cifi_test):
  uv run ruff format --check app tests scripts   128 files already formatted
  uv run ruff check app tests scripts            All checks passed!
  uv run mypy app                                Success: no issues found in 87 source files
  uv run pytest -o addopts="" -q                 459 passed, 1 warning in 30.61s
                                                 (known Starlette httpx deprecation warning)
  uv run alembic check                           No new upgrade operations detected.
  uv run --with pip-audit pip-audit              No known vulnerabilities found
  uvx bandit -q -r app                           clean

frontend:
  npm run typecheck                              clean (app + E2E tsconfig)
  npm run lint                                   clean
  npm test                                       3 files, 12 tests passed in 1.21s
  npm run build                                  succeeded (45 modules; JS 307.36 kB, CSS 14.85 kB)
  npm audit --audit-level=high                   found 0 vulnerabilities
  npm run test:e2e                               4 passed (6.7s)
    ✓ unauthenticated visitors are sent to the GitHub login entry point
    ✓ developer monitors, reads a run report and hostile log text stays text
    ✓ developer queues an investigation completed by a real Celery worker
    ✓ viewer sees read-only controls, can read a report and can sign out
```

### Not done in Phase 14 (tracked)

- No live GitHub OAuth/App flows in the browser (credentials unavailable);
  specs never call GitHub. OAuth/App behavior remains covered by backend
  integration tests with injected HTTP transports.
- E2E runs against the Vite dev server, not production static hosting/CSP
  (Phase 17).
- E2E is not wired into CI yet (Phase 18) and requires local Docker Compose
  PostgreSQL/Redis plus installed Chromium.
- Chromium only, single worker, serial specs; no cross-browser/mobile matrix.
- The queued-run fixture is seeded directly in PostgreSQL (real worker and
  broker path verified); live GitHub webhook -> worker -> report is still not
  exercised end to end.
- Rate limiting (Phase 15), observability (Phase 16), deployment (Phase 17)
  and CI (Phase 18) remain.

## Phase 15 - security hardening: rate limiting and audit logging (complete)

### Why / what / how

- **Rate limiting** (`app/security/rate_limit.py`, `RateLimitMiddleware` in
  `app/api/middleware.py`): fixed-window counters keyed by `bucket + resolved
  client IP`, using a single atomic Redis Lua script (`INCR` + `PEXPIRE` +
  `PTTL`) when `REDIS_URL` is set so limits are shared across API processes;
  without Redis (local/test) a bounded in-process limiter is used, and a
  backend error logs a throttled warning and falls back in-process so a limiter
  outage does not take down the API. All buckets use IP identity on purpose:
  session-cookie-derived keys would let an attacker rotate arbitrary cookie
  values to mint unlimited fresh buckets and grow Redis; NAT sharing is the
  documented trade-off.
- **Proxy trust** (`app/security/client_ip.py`): `X-Forwarded-For` is
  spoofable, so it is ignored unless `RATE_LIMIT_TRUSTED_PROXY_HOPS=N` is set
  to the exact number of trusted proxies; the client address is the Nth entry
  from the right, only valid IPs are accepted, otherwise the socket peer is
  used. The same resolver feeds audit IP attribution.
- **Bounded keys/headers**: limiter keys are HMAC-SHA256 (plain SHA-256 if no
  `SECRET_KEY`) of the bucket and IP under `RATE_LIMIT_KEY_PREFIX`; raw IPs and
  tokens never become Redis keys or log fields. Rejections return the standard
  `429 rate_limited` envelope with `Retry-After`, `X-RateLimit-Limit` and
  `X-RateLimit-Remaining: 0`; middleware order
  `RequestID -> SecurityHeaders -> CORS -> RateLimit -> CSRF -> BodySizeLimit`
  preserves request id/security/CORS headers and rejects abuse before CSRF or
  body parsing. Buckets: auth (/auth/*), webhook (POST /webhooks/github),
  mutation (unsafe /api/v1) and read (GET/HEAD/OPTIONS /api/v1). Production
  validation rejects `RATE_LIMIT_ENABLED=false` and invalid key prefixes.
- **Audit log** (`app/services/audit.py`, existing `audit_logs` table,
  `app/repositories/audit.py`, `app/schemas/audit.py`): append-only rows staged
  in the caller's SQLAlchemy session so they commit atomically with the state
  change. Contexts are explicitly identifiers/enums/booleans, recursively
  sanitised, depth/size bounded (4 KB cap, overflow becomes
  `{"truncated": true}`), resource id capped at 64 chars, IP at 45, User-Agent
  at 512 with control characters stripped. Events: `auth.login`/`auth.logout`
  (organisation-less), member role update/removal (no-op role update writes
  nothing), repository monitoring update, GitHub installation flow start/link/
  sync/unlink, workflow run sync/log fetch/read/analysis, and investigation
  inline classification/queue/report read/completed/failed/requeued (worker and
  recovery transitions are system events with a null actor).
- **Audit read API**: `GET /api/v1/organizations/{organization_id}/audit-logs`
  requires admin+ via `AdminAccess`, is newest-first with `limit` 1-100
  (default 50), returns actor login/IP/User-Agent/context/timestamp, never
  exposes secret-shaped fields, and hides organisation-less auth events.
  Viewer/developer get `403`, non-members/cross-tenant admins get `404`.
- **Security review outcomes** (Phase 15): audit contexts carry no raw logs,
  tokens or cookies and OpenAPI contract tests still pass; evidence excerpts
  already bounded (<=500 chars), control-stripped, derived only from redacted
  stored logs, and retention follows the report/run lifecycle (no separate TTL
  yet); log retention/purge already runs on Celery Beat; headers on 429/CORS
  verified; remaining abuse/retention gaps are recorded below and in the
  threat model rather than claimed as implemented.

### Implemented files

- `backend/app/security/rate_limit.py`, `backend/app/security/client_ip.py`.
- `backend/app/services/audit.py`, `backend/app/repositories/audit.py`,
  `backend/app/schemas/audit.py`.
- Updates to `app/core/config.py`, `app/main.py`, `app/api/middleware.py`,
  auth/organization/repository/github_app/workflows/investigations/webhooks
  routes/services and `app/services/investigation_jobs.py`.
- Tests: `tests/unit/test_rate_limit.py`, `tests/unit/test_audit.py`,
  `tests/integration/test_rate_limit_middleware.py`,
  `tests/integration/test_audit_api.py`, additions to
  `tests/unit/test_config.py`, `tests/unit/test_openapi_docs.py` and
  `tests/integration/test_orchestration_jobs.py`.
- Docs/config: `.env.example` rate-limit settings, `docs/api/README.md`,
  regenerated `docs/api/openapi.json` (29 paths), threat model v1.11, security
  architecture v1.10, README/CHANGELOG.

### Verification (actually run)

```text
backend (with .env sourced and TEST_DATABASE_URL -> cifi_test):
  uv run ruff format --check app tests scripts   137 files already formatted
  uv run ruff check app tests scripts            All checks passed!
  uv run mypy app                                Success: no issues found in 92 source files
  uv run pytest -o addopts="" -q                 508 passed, 1 warning in 32.11s
                                                 (known Starlette httpx deprecation warning)
  uv run alembic check                           No new upgrade operations detected.
  uv run --with pip-audit pip-audit              No known vulnerabilities found
  uvx bandit -q -r app                           clean

real local Redis Lua limiter smoke check (unique test key, deleted afterwards):
  first:  RateLimitDecision(allowed=True, limit=2, remaining=1, retry_after=5)
  second: RateLimitDecision(allowed=True, limit=2, remaining=0, retry_after=5)
  third:  RateLimitDecision(allowed=False, limit=2, remaining=0, retry_after=5)

frontend:
  npm run typecheck                              clean (app + E2E tsconfig)
  npm run lint                                   clean
  npm test                                       3 files, 12 tests passed in 1.10s
  npm run build                                  succeeded (45 modules; JS 307.36 kB, CSS 14.85 kB)
  npm audit --audit-level=high                   found 0 vulnerabilities
  npm run test:e2e                               4 passed (6.6s)
    ✓ unauthenticated visitors are sent to the GitHub login entry point
    ✓ developer monitors, reads a run report and hostile log text stays text
    ✓ developer queues an investigation completed by a real Celery worker
    ✓ viewer sees read-only controls, can read a report and can sign out
```

### Not done in Phase 15 (tracked)

- No edge/WAF DDoS protection and no per-tenant task quota; rate limits are
  per-IP (NAT clients share budgets), in-process fallback is per worker
  process, and API/webhook ingestion still performs bounded synchronous DB
  work.
- No automated audit-log retention/purge and no DB-level append-only
  grant/trigger yet; audit rows (IP/User-Agent/bounded context) are append-only
  by application behaviour only and are visible to organisation admins/owners.
- No separate TTL for persisted evidence excerpts (retention follows the
  report/run lifecycle); redaction remains pattern-based.
- Live GitHub OAuth/App/webhook -> worker E2E and observability (Phase 16),
  deployment (Phase 17), CI/CD (Phase 18) remain.

## Phase 16 - observability: structured logs, metrics and task correlation (complete)

### Why / what / how

- **Structured logging** (`app/core/logging.py`): `log_event` attaches safe
  lower-case fields; `JsonFormatter` merges only allowlisted field names,
  redacts sensitive key names, recursively sanitises nested mappings/lists
  with bounded depth (3) and item count (20), strips control characters,
  truncates values to 512 chars and messages to 2048 chars, and applies the
  existing pattern-based CI-log secret redaction to messages, field values and
  exception text. Local text output also redacts secret shapes. Redaction is
  defence in depth; callers must still avoid logging secrets.
- **Request observability** (`RequestObservabilityMiddleware`): one
  `http.request.completed` event and bounded HTTP metrics per request using
  normalised method, matched route template (or `unmatched`) and status code;
  health probes and `/metrics` scrapes are skipped. Query strings, headers,
  IPs, user ids and tenant ids are never logged or labelled. Middleware order
  is `RequestID -> RequestObservability -> SecurityHeaders -> CORS ->
  RateLimit -> CSRF -> BodySizeLimit -> app`.
- **Metrics registry** (`app/core/metrics.py`): dependency-free, thread-safe,
  bounded Prometheus text registry (counters, gauges, histograms). Domain
  labels are fixed enums; HTTP labels are method/route template/status; each
  metric caps distinct series (overflow folds into `other`). Metrics are per
  process and reset on restart. Instrumented: HTTP request count/duration/
  in-flight, rate-limit rejections and limiter backend errors, readiness
  outcomes, webhook events by normalised event/outcome, investigation outcomes
  by mode/outcome, purged log counts.
- **`GET /metrics`** (`app/api/metrics.py`): enabled in development/test by
  default; disabled in production unless `METRICS_ENABLED=true` and
  `METRICS_BEARER_TOKEN` (16-256 chars, `SecretStr`, validated without
  echoing) are configured. When a token is configured, requests require
  `Authorization: Bearer <token>` compared as SHA-256 digests in constant
  time; responses use `Cache-Control: no-store`. `/metrics` is not covered by
  the `/api/v1` rate-limit buckets and must be restricted at ingress/network.
- **Celery correlation** (`app/orchestration/dispatcher.py`,
  `app/orchestration/tasks.py`, `app/orchestration/worker.py`): dispatcher
  propagates the current request id in Celery task `headers` (not task
  arguments); task wrappers bind it (or fall back to the Celery task id) and
  emit structured start/finish/retry events with safe ids, outcome enums,
  counts and durations; worker logging uses the same formatter.
- **Alternatives documented** in `docs/adr/0006-observability.md`: rejected
  `prometheus_client` dependency, OpenTelemetry collector, Sentry SDK, raw
  path labels and always-public metrics.

### Implemented files

- `backend/app/core/metrics.py`, `backend/app/api/metrics.py`.
- Updates to `app/core/logging.py`, `app/core/request_context.py`,
  `app/core/config.py`, `app/api/middleware.py`, `app/main.py`,
  `app/security/rate_limit.py`, `app/services/health.py`,
  `app/services/webhooks.py`, `app/services/investigations.py`,
  `app/services/investigation_jobs.py`, `app/orchestration/dispatcher.py`,
  `app/orchestration/tasks.py`, `app/orchestration/worker.py`.
- Tests: `tests/unit/test_logging.py`, `tests/unit/test_metrics.py`,
  `tests/integration/test_observability_api.py`, additions to
  `tests/unit/test_config.py`, `tests/unit/test_orchestration.py`,
  `tests/integration/test_webhooks.py`,
  `tests/integration/test_orchestration_jobs.py`.
- Docs/config: `.env.example` metrics settings, `docs/api/README.md`,
  regenerated `docs/api/openapi.json` (30 paths), `docs/adr/0006-observability.md`,
  architecture overview, threat model v1.12, security architecture v1.11,
  README/CHANGELOG.

### Verification (actually run)

```text
backend (with .env sourced and TEST_DATABASE_URL -> cifi_test):
  uv run ruff format --check app tests scripts   142 files already formatted
  uv run ruff check app tests scripts            All checks passed!
  uv run mypy app                                Success: no issues found in 94 source files
  uv run pytest -o addopts="" -q                 544 passed, 1 warning in 32.77s
                                                 (known Starlette httpx deprecation warning)
  uv run alembic check                           No new upgrade operations detected.
  uv run --with pip-audit pip-audit              No known vulnerabilities found
  uvx bandit -q -r app                           clean

frontend:
  npm run typecheck                              clean (app + E2E tsconfig)
  npm run lint                                   clean
  npm test                                       3 files, 12 tests passed in 1.10s
  npm run build                                  succeeded (45 modules; JS 307.36 kB, CSS 14.85 kB)
  npm audit --audit-level=high                   found 0 vulnerabilities
  npm run test:e2e                               4 passed (6.5s)
    ✓ unauthenticated visitors are sent to the GitHub login entry point
    ✓ developer monitors, reads a run report and hostile log text stays text
    ✓ developer queues an investigation completed by a real Celery worker
    ✓ viewer sees read-only controls, can read a report and can sign out
```

### Not done in Phase 16 (tracked)

- No centralized log shipping/retention policy; logs are structured/redacted
  on stdout and retention/aggregation depends on the deployment log platform.
- No distributed tracing spans or error-tracking SDK (no collector/credentials
  locally); request/task correlation plus structured exception logs are the
  baseline.
- Metrics are per process; Celery workers do not expose an HTTP metrics
  endpoint yet (worker outcomes are visible through correlated structured
  logs; the investigation outcome metric is recorded in the worker process
  and in the API process for inline runs).
- `/metrics` is not covered by the `/api/v1` rate-limit buckets; restrict it
  at ingress/network when enabled. The metrics bearer token is static.
- Audit-log retention/purge and DB-level append-only grants remain open
  (Phase 15 gap).
- Live GitHub OAuth/App/webhook -> worker E2E, deployment (Phase 17), CI/CD
  (Phase 18) remain.

## Phase 17 - Dockerization & deployment (complete)

### Why / what / how

- **Backend image** (`backend/Dockerfile`, `backend/.dockerignore`): one
  multi-stage image shared by API, worker, Beat and the migration job. The
  builder installs locked runtime dependencies from `uv.lock`
  (`uv sync --frozen --no-dev --extra s3 --no-install-project`, including
  explicit `packaging>=24,<27` which was already locked for pytest) and copies
  only `app/`, `alembic/` and `alembic.ini`; the runtime is
  `python:3.13-slim-bookworm` with uid/gid `10001`, no build tools, no `.env`
  files, `PYTHONDONTWRITEBYTECODE=1`, `HOME=/tmp` and a pre-created writable
  `/var/lib/cifi/logs` directory. Uvicorn runs with `--no-proxy-headers` so
  client-IP trust stays governed by `RATE_LIMIT_TRUSTED_PROXY_HOPS`.
- **Frontend image** (`frontend/Dockerfile`, `frontend/.dockerignore`,
  `frontend/nginx.conf`): Node 24 builds the Vite SPA with `npm ci`; the
  runtime is `nginxinc/nginx-unprivileged:1.27-alpine` (uid `101`, port
  `8080`) serving `dist/` and proxying `/api/` and `/health*` to `api:8000` for
  a same-origin deployment. `server_tokens off`, `client_max_body_size 1m`,
  SPA fallback and long-lived `/assets/` caching; CSP
  `default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors
  'none'; form-action 'self'; script-src 'self'; style-src 'self'; img-src
  'self' data: https://avatars.githubusercontent.com; connect-src 'self';
  font-src 'self'` plus nosniff/frame-deny/referrer/permissions/COOP headers;
  `/metrics` always returns `404`. HSTS is expected at the external TLS
  terminator, not on plain HTTP inside the host.
- **Production Compose** (`docker-compose.prod.yml`): `postgres` and `redis`
  (internal-only, no published ports, healthchecks, `no-new-privileges`),
  one-shot `migrate` (`alembic upgrade head` as the schema owner) and
  `db-init` (runs the grant SQL via `psql --host postgres`), then `api`,
  `worker` (queue `investigations`), `beat` (schedule on tmpfs) and `frontend`
  (published only on `127.0.0.1:${FRONTEND_PORT:-8080}`). Long-running app
  services use the `x-hardening` anchor: `read_only: true`, `tmpfs: [/tmp]`,
  `cap_drop: [ALL]`, `no-new-privileges:true`; frontend adds a writable
  `/var/cache/nginx` tmpfs. No privileged mode, Docker socket or host bind
  mounts. Service environment defaults to `.env.production` (override with
  `APP_ENV_FILE`); owner/runtime DB passwords are blanked for services that do
  not need them, and Compose injects `DATABASE_URL` for `APP_DB_USER` plus
  `REDIS_URL` for API/worker/beat. Production defaults are explicit
  (`ENVIRONMENT=production`, `ORCHESTRATION_BACKEND=celery`,
  `RATE_LIMIT_ENABLED=true`, `RATE_LIMIT_TRUSTED_PROXY_HOPS=1`, metrics
  disabled unless token configured).
- **Least-privilege runtime role**
  (`infrastructure/postgres/init-runtime-role.sql`): idempotently creates/
  updates `APP_DB_USER`, grants `CONNECT`, schema `USAGE` and table/sequence
  DML only, revokes `CREATE` on `public`, revokes `alembic_version` writes and
  `audit_logs` UPDATE/DELETE/TRUNCATE. Runtime services connect as
  `cifi_app`; only `migrate`/`db-init` use the owner role.
- **Deployment docs/config**: `docs/deployment/README.md` (topology,
  configuration, TLS/reverse-proxy/ingress example and `/metrics` restrictions,
  health/readiness/metrics, backup/restore, implemented vs **Planned**
  controls, verification record) and `docs/deployment/RUNBOOK.md` (deploy/
  update/rollback, backup/restore drill, Redis loss and PostgreSQL outage,
  secret rotation, logs/metrics, worker scaling, incident checklist).
  `.env.example` documents `APP_DB_USER`/`APP_DB_PASSWORD`, production
  overrides and `FRONTEND_PORT`. README/architecture overview/changelog
  updated; threat model v1.13 (T18 implemented with residual gaps; T06/T07/
  T12/T15 updated) and security architecture v1.12 (new §2.13).
- **Alternatives/decisions**: kept a single backend image (same code/deps for
  API/worker/beat/migrate, fewer artifacts) instead of four images; chose
  unprivileged nginx to serve the SPA and proxy same-origin API rather than
  shipping nginx inside the API image; kept host `.env.production` (`0600`) as
  the baseline secret delivery because no secret manager is provisioned
  (Docker/orchestrator secrets **Planned**); single-host Compose reference
  instead of Kubernetes/ECS (multi-host **Planned**); preserved local
  `docker-compose.yml` unchanged. A public host, TLS certificate, real GitHub
  credentials and Trivy were unavailable locally, so no public deployment was
  performed and image vulnerability scanning is tracked for Phase 18 CI.

### Implemented files

- `backend/Dockerfile`, `backend/.dockerignore`, `frontend/Dockerfile`,
  `frontend/.dockerignore`, `frontend/nginx.conf`,
  `docker-compose.prod.yml`, `infrastructure/postgres/init-runtime-role.sql`.
- `backend/pyproject.toml`, `backend/uv.lock` (explicit `packaging`).
- `backend/tests/unit/test_deployment_config.py` (8 static invariant tests).
- `docs/deployment/README.md`, `docs/deployment/RUNBOOK.md`.
- Updates to `.env.example`, `README.md`, `CHANGELOG.md`,
  `docs/architecture/overview.md`, `docs/security/THREAT_MODEL.md`,
  `docs/security/SECURITY_ARCHITECTURE.md`, `DEVELOPMENT_PROGRESS.md`.

### Verification (actually run)

```text
backend (with .env sourced and TEST_DATABASE_URL -> cifi_test):
  uv run ruff format --check app tests scripts   143 files already formatted
  uv run ruff check app tests scripts            All checks passed!
  uv run mypy app                                Success: no issues found in 94 source files
  uv run pytest -o addopts="" -q                 552 passed, 1 warning in 36.42s
                                                 (known Starlette httpx deprecation warning)
  uv lock --check                                resolved 69 packages (lock consistent)
  uv run alembic check                           No new upgrade operations detected.
  uv run --with pip-audit pip-audit              No known vulnerabilities found
  uvx bandit -q -r app                           clean

frontend:
  npm run typecheck                              clean (app + E2E tsconfig)
  npm run lint                                   clean
  npm test                                       3 files, 12 tests passed in 1.34s
  npm run build                                  succeeded (45 modules; JS 307.36 kB, CSS 14.85 kB)
  npm audit --audit-level=high                   found 0 vulnerabilities
  npm run test:e2e                               4 passed (6.8s)
    ✓ unauthenticated visitors are sent to the GitHub login entry point
    ✓ developer monitors, reads a run report and hostile log text stays text
    ✓ developer queues an investigation completed by a real Celery worker
    ✓ viewer sees read-only controls, can read a report and can sign out

production-style Compose (temporary fake env file, torn down with -v afterwards):
  compose --env-file .env.production -f docker-compose.prod.yml config  OK
  compose --env-file .env.production -f docker-compose.prod.yml build   OK (all 5 app images)
  compose --env-file .env.production -f docker-compose.prod.yml up -d   OK
  compose ... ps: postgres/redis/api/worker/frontend healthy, beat up   OK
  migrate exit 0 (5 migrations to 8b6f4c2a91d3), db-init exit 0         OK
  runtime role privilege probes:
    audit_logs cifi_app SELECT/INSERT/UPDATE/DELETE/TRUNCATE = t/t/f/f/f
    audit_logs UPDATE probe -> permission denied
    alembic_version SELECT/INSERT/UPDATE = t/f/f
    public CREATE = f; CREATE TABLE probe -> permission denied
    organizations DML = t/t/t/t
  curl frontend /: 200; CSP + security headers present
  curl frontend /health: 200 JSON; /health/ready: 200 JSON database true
  curl frontend /api/v1/auth/me: 401 JSON envelope (proxy works)
  curl frontend /metrics: 404
  api /metrics direct: no token 401 Bearer; wrong token 401 Bearer;
    good token 200 Prometheus text, Cache-Control no-store, token not in body
  docker inspect: api/worker/beat uid 10001, frontend uid 101,
    read_only_rootfs true, cap_drop [ALL], privileged false,
    no-new-privileges true, no bind mounts, no docker.sock; only frontend port published
  log_data volume writable by uid 10001 in worker
  pg_dump + restore into scratch DB: 21 tables, alembic head 8b6f4c2a91d3 OK
  Playwright smoke of built SPA on :18080: HTTP 200, login page renders,
    "Sign in with GitHub" present, no page errors/CSP violations
    (one expected 401 from unauthenticated /api/v1/auth/me)
  Trivy / Docker Scout scan: NOT RUN (Trivy not installed; Docker Scout needs Docker ID login)
```

### Not done in Phase 17 (tracked)

- No public deployment/TLS certificate/DNS or external ingress proxy was
  provisioned; live GitHub OAuth/App/webhook -> worker -> report on the
  production stack has not been exercised (no real credentials).
- Image vulnerability scanning (Trivy/SBOM/signing), digest pinning and
  automated rebuilds are **Planned for Phase 18 CI**; base images are
  version-pinned tags, not digests.
- PostgreSQL and Redis use official images with default users and without
  read-only rootfs/`cap_drop`; hardening them, TLS to PostgreSQL/Redis, and a
  secret manager instead of `.env.production` are **Planned**.
- Backup automation (encrypted offsite copies), centralized log shipping,
  worker metrics endpoint, tracing/alerting, Prometheus/Grafana, monitoring
  stack and real S3/MinIO integration are **Planned**.
- Multi-host deployment, autoscaling, rolling zero-downtime deploys and
  Kubernetes/ECS manifests are **Planned**; the stack is a single-host
  reference with a shared `log_data` volume.
- Playwright E2E runs against the isolated local seeded stack, not the
  production Compose stack, and is not wired into CI until Phase 18.

## Phase 18 - CI/CD (complete)

### Why / what / how

- **Why GitHub Actions on a public repo:** CI must run on the host the code
  lives on, with a token that can read the repo only. No self-hosted runner,
  registry account or production secret was available, so the design keeps
  every job read-only and self-contained.
- **Workflow** (`.github/workflows/ci.yml`): triggers on push/PR to `main`,
  a weekly Monday 03:17 UTC schedule (fresh vulnerability advisories) and
  `workflow_dispatch`; `permissions: contents: read`; concurrency group
  cancelling superseded PR runs only; no `pull_request_target`; no repository
  secrets. Six jobs:
  - `Workflow lint`: actionlint 1.7.12 (digest-pinned image) validates the
    workflow itself.
  - `Backend checks`: PostgreSQL 16 + Redis 7 service containers (`cifi_test`
    DB, loopback password `cifi_ci_test` for the ephemeral CI service only),
    `uv sync --frozen --extra s3`, Ruff format/check, mypy, `alembic upgrade
    head` + `alembic check`, OpenAPI export diff against
    `docs/api/openapi.json`, full `pytest`; `SECRET_KEY` generated per run
    with `openssl rand -hex 32`.
  - `Frontend checks`: Node 24, `npm ci`, typecheck, ESLint, Vitest,
    production build, `npm audit --audit-level=high`.
  - `Security scans`: full-history checkout and Gitleaks 8.30.1 (digest-pinned)
    with `.gitleaks.toml`; Semgrep 1.189.0 (digest-pinned) with
    `p/python`/`p/secrets`/`p/typescript` on `backend/app`,
    `backend/scripts`, `frontend/src`; Bandit 1.9.4; pip-audit 2.10.1.
  - `Container build and scan`: Buildx builds `backend` and `frontend` with
    `load: true`, `push: false` and GHA cache; Trivy 0.77.0 (digest-pinned)
    generates CycloneDX SBOM artifacts (14 days) and fails on fixable
    HIGH/CRITICAL findings (`--scanners vuln --severity HIGH,CRITICAL
    --ignore-unfixed --exit-code 1`).
  - `Playwright E2E`: PostgreSQL/Redis services, locked backend/frontend
    installs, Chromium, `npm run test:e2e` against isolated seeded
    `cifi_e2e` with a real Celery worker. Failure diagnostics upload
    `frontend/playwright-report/`, `frontend/test-results/` and
    `frontend/e2e/.tmp/*.log` only; `.tmp/fixtures.json` (test-only tokens) is
    deliberately excluded.
- **Supply chain hardening:** all third-party Actions pinned to full 40-char
  commit SHAs (`actions/checkout` v7.0.1, `actions/setup-node` v7.2.0,
  `actions/upload-artifact` v7.0.2, `astral-sh/setup-uv` v10.4.2,
  `docker/setup-buildx-action` v4.4.1, `docker/build-push-action` v7.4.0)
  with version comments; `persist-credentials: false` on every checkout;
  scanner images pinned by digest. `postgres:16-alpine`, `redis:7-alpine` and
  Dockerfile base images remain version tags (digest pinning **Planned**).
  No registry push, image signing/attestation or automated deployment exists
  (**Planned**).
- **Dependabot** (`.github/dependabot.yml`): weekly (Monday 04:00 UTC, max 5
  open PRs each) for `uv` in `/backend`, `npm` in `/frontend`,
  `github-actions` in `/`, `docker` in `/backend` and `/frontend`, and
  `docker-compose` in `/` (Dependabot's `docker` ecosystem does not scan
  Compose files). Minor/patch updates grouped for uv/npm/Actions; no
  auto-merge.
- **Scan-driven fixes:**
  - `.gitleaks.toml`: keeps `useDefault = true`; single allowlist with
    `condition = "AND"`, `regexTarget = "line"`, scoped to
    `backend/tests/unit/test_redaction.py`, `frontend/e2e/run-e2e.mjs` and
    `backend/tests/unit/test_ci_config.py` for exact fake fixture strings only
    (including historical E2E commits and one historical dummy literal removed
    from the CI-config test after the first CI run caught it).
  - `frontend/e2e/run-e2e.mjs` now generates a random per-run
    `SECRET_KEY` (`randomBytes(32).toString("hex")`) instead of a fixed test
    value.
  - `backend/scripts/seed_e2e.py` replaced dynamic f-string `text()` SQL with
    regex-validated database name plus metadata-derived table names via
    `exec_driver_sql`; Semgrep 0 findings.
  - Backend image: removed `pip` and its vendored packages from the runtime
    (`python -m pip uninstall --yes pip` + cleanup) fixing Trivy HIGH findings
    in pip-vendored `msgpack`, `setuptools` and `urllib3`.
  - Frontend image: `nginxinc/nginx-unprivileged:1.30.6-alpine`, removed
    unused nginx modules (`xslt`, `geoip`, `image-filter`, `njs`), unpinned
    nginx from `/etc/apk/world`, `apk upgrade --no-cache` (nginx 1.30.9),
    kept `USER 101`; fixes CRITICAL/HIGH nginx/Alpine CVEs.
- **Docs/testing:** `docs/ci-cd/README.md` (jobs/required checks, pinning,
  supply-chain posture, Dependabot, branch protection/CD as **Planned** with
  example API payload, local commands, verification record);
  `backend/tests/unit/test_ci_config.py` (7 static invariant tests) and updated
  `backend/tests/unit/test_deployment_config.py` (Dockerfile invariants).
  README, deployment guide, architecture overview, threat model v1.14 and
  security architecture v1.13 updated.

### Implemented files

- `.github/workflows/ci.yml`, `.github/dependabot.yml`, `.gitleaks.toml`.
- `backend/Dockerfile`, `frontend/Dockerfile`.
- `backend/scripts/seed_e2e.py`, `frontend/e2e/run-e2e.mjs`.
- `backend/tests/unit/test_ci_config.py`,
  `backend/tests/unit/test_deployment_config.py`.
- `docs/ci-cd/README.md`, `docs/deployment/README.md`,
  `docs/architecture/overview.md`, `docs/security/THREAT_MODEL.md`,
  `docs/security/SECURITY_ARCHITECTURE.md`, `README.md`, `CHANGELOG.md`,
  `DEVELOPMENT_PROGRESS.md`.

### Verification (actually run, 2026-12-26)

```text
backend (with .env sourced and TEST_DATABASE_URL -> cifi_test):
  uv run ruff format --check app tests scripts   144 files already formatted
  uv run ruff check app tests scripts            All checks passed!
  uv run mypy app                                Success: no issues found in 94 source files
  uv lock --check                                resolved 69 packages (lock consistent)
  uv run alembic upgrade head + alembic check    No new upgrade operations detected.
  scripts/export_openapi.py + diff               30 paths; no drift
  uv run --with pip-audit==2.10.1 pip-audit      No known vulnerabilities found
  uvx --from bandit==1.9.4 bandit -q -r app      clean (exit 0)
  uv run pytest -o addopts="" -q                 559 passed, 1 warning in 36.51s
                                                 (known Starlette httpx deprecation warning)

frontend:
  npm run typecheck                              clean (app + E2E tsconfig)
  npm run lint                                   clean
  npm test                                       3 files, 12 tests passed
  npm run build                                  built (45 modules; JS 307.36 kB, CSS 14.85 kB)
  npm audit --audit-level=high                   found 0 vulnerabilities
  npm run test:e2e                               4 passed (7.0s)

workflow / security / containers:
  actionlint .github/workflows/ci.yml            exit 0 (no findings)
  YAML parse (.github/*.yml via Ruby YAML)       Hash (valid)
  Gitleaks 8.30.1 full-history detect            no leaks found (18 commits after follow-up)
  Semgrep 1.189.0 p/python,p/secrets,p/typescript 0 findings on 126 files / 261 rules
  Trivy 0.77.0 image scan (HIGH,CRITICAL --ignore-unfixed --exit-code 1):
    cifi-backend:ci-test                         clean (0 findings)
    cifi-frontend:ci-test                        clean (0 findings)
  Trivy CycloneDX SBOM                           valid spec 1.7 (backend 153 components,
                                                 frontend 32 components)
  image checks                                   backend uid 10001:10001, pip removed;
                                                 frontend uid 101:101, nginx 1.30.9
  production Compose smoke (updated images, fake temp env, torn down -v):
    config/build/up OK; /health/ready 200 through nginx; / 200 with CSP/security
    headers; /metrics via frontend 404; frontend uid 101, nginx 1.30.9

GitHub Actions (observed via public API 2026-12-26):
  run 51952583196 (67f7860, first push):
    Workflow lint / Backend checks / Frontend checks / Container build and scan /
    Playwright E2E: success; Security scans: failure (Gitleaks caught duplicated
    fake fixture literal in new test_ci_config.py)
  follow-up commit d35d5e9 removed the literal and scoped the historical
  allowlist; run 51952749110 (d35d5e9) completed success with all six jobs
  successful:
    Workflow lint, Backend checks, Frontend checks, Security scans,
    Container build and scan, Playwright E2E
  Dependabot: update workflow active; opened 13 PRs (not merged)
  Branch protection API: requires authentication; still **Planned**
```

### Not done in Phase 18 (tracked, not claimed)

- Branch protection, required checks enforcement, dependency-review action,
  CodeQL/code-scanning SARIF upload and secret scanning/push protection are
  **Planned** (require repository admin settings; unauthenticated API returned
  `401 Requires authentication`). Remote CI itself was observed successful on
  `d35d5e9` (run 51952749110) after the first run caught a duplicated fake
  fixture literal in the new CI config test; Dependabot opened 13 PRs, none
  merged.
- No registry push, image signing/attestation, digest pinning of base/service
  images or automated deployment workflow (continuous deployment **Planned**).
- No public deployment/TLS proxy; production Compose remains verified on
  localhost only. Live GitHub OAuth/App/webhook flows and real S3 remain
  unverified for lack of external credentials/services.
- Stateful PostgreSQL/Redis hardening, TLS to datastores, secret manager,
  encrypted offsite backups, centralized logs/tracing/alerting and multi-host
  scaling remain **Planned** (Phase 17 backlog).

## Phase 19 - Final integration & validation (complete)

### Why / what / how

- **Why:** before documentation polish and repository sync, freeze the code at
  the last implementation commit (`5436c56`), re-run every gate from a clean
  working tree, observe the remote CI run, and exercise the production-style
  Compose stack end to end instead of relying on earlier phase logs.
- **What:** no product-code changes were needed. Validation covered backend
  static/unit/integration tests, frontend unit/build tests, isolated-stack
  Playwright E2E, security and container scans, GitHub Actions, and the
  production-style Compose stack including database role separation,
  backup/restore and a real-browser smoke of the built SPA. Documentation
  defects found during review were fixed in this phase.
- **How:** all checks below were run on 2026-12-26 against the working tree at
  `5436c56`; the production stack used a temporary fake `.env.production`
  (`0600`) passed via `--env-file`/`APP_ENV_FILE` and was torn down with
  `down -v` (no secrets, containers or volumes left behind). The commit that
  records this report is docs-only.

### Verification (actually run, 2026-12-26)

```text
backend (with .env sourced and TEST_DATABASE_URL -> cifi_test):
  uv run ruff format --check app tests scripts   144 files already formatted
  uv run ruff check app tests scripts            All checks passed!
  uv run mypy app                                Success: no issues found in 94 source files
  uv lock --check                                69 packages resolved, lock consistent
  uv run alembic upgrade head + alembic check    No new upgrade operations detected.
  scripts/export_openapi.py + diff               30 paths; no drift
  uv run --with pip-audit==2.10.1 pip-audit      No known vulnerabilities found
  uvx --from bandit==1.9.4 bandit -q -r app      clean (exit 0)
  uv run pytest -o addopts="" -q                 559 passed, 1 warning in 37.92s
                                                 (known Starlette httpx deprecation warning)

frontend:
  npm run typecheck                              clean (app + E2E tsconfig)
  npm run lint                                   clean
  npm test                                       3 files, 12 tests passed
  npm run build                                  45 modules; JS 307.36 kB, CSS 14.85 kB
  npm audit --audit-level=high                   found 0 vulnerabilities
  npm run test:e2e                               4 passed (7.4s)

security / containers:
  Gitleaks 8.30.1 full-history detect            20 commits scanned, no leaks found
  Semgrep 1.189.0 p/python,p/secrets,p/typescript 0 findings (126 targets / 261 rules)
  actionlint 1.7.12 image on ci.yml              exit 0
  Trivy 0.77.0 HIGH/CRITICAL image scan          cifi-backend:ci-test clean (0);
                                                 cifi-frontend:ci-test clean (0)
  Trivy CycloneDX SBOM                           backend spec 1.7 / 153 components;
                                                 frontend spec 1.7 / 32 components
  production image inspection                    api/worker/beat uid 10001:10001, frontend
                                                 uid 101, read_only + cap_drop ALL +
                                                 no-new-privileges, no docker.sock, no
                                                 bind mounts; postgres/redis publish no
                                                 host ports; pip absent from backend

production Compose stack (config/build/up/down -v, fake temp env):
  migrate + db-init                              exit 0; head 8b6f4c2a91d3; 21 tables
  /health/ready through nginx                    200 {"status":"ok","checks":{"database":"ok"}}
  / and /health                                  200 with CSP + security headers
  /api/v1/auth/me through nginx                  401 {"error":{"code":"unauthenticated",...}}
  /api/v1/auth/github/login (no OAuth creds)     503 oauth_not_configured
  /metrics through nginx                         404
  /metrics direct (no token)                     401 Bearer; with token 200 text/plain,
                                                 Cache-Control: no-store, token not in body
  /docs, /openapi.json direct on api             404 (disabled in production)
  /docs through nginx                            200 SPA index.html fallback (not API docs)
  runtime role probes                            audit SELECT/INSERT t, UPDATE/DELETE/
                                                 TRUNCATE f; alembic SELECT t, writes f;
                                                 schema CREATE f; domain DML t/t/t/t;
                                                 UPDATE audit_logs and CREATE TABLE as
                                                 cifi_app -> permission denied
  pg_dump + restore drill                        21 tables, alembic 8b6f4c2a91d3
  container logs                                 none of the fake secret values appeared
  Chromium smoke of built SPA via nginx          / -> /login; login heading + link
                                                 ("/api/v1/auth/github/login"); CSP present;
                                                 no session cookie/storage; no page errors;
                                                 one expected console 401 from unauthenticated
                                                 /api/v1/auth/me

GitHub Actions (observed via public API 2026-12-26):
  run 51959969503 (push 5436c56)                 completed success
    Workflow lint, Backend checks, Frontend checks, Security scans,
    Container build and scan, Playwright E2E     all success
  https://github.com/raghukanna77/CI-CD-failure-Investigation/actions/runs/51959969503
  branch protection endpoint                    401 Requires authentication; **Planned**
```

### Defects found and fixed during Phase 19

- `docs/security/SECURITY_ARCHITECTURE.md` had an unclosed fenced code block
  before the Phase 17 runtime checks and stale "Trivy not verified" notes;
  fixed the fence and updated verification text (Trivy/SBOM are verified
  locally and in CI; Docker Scout is still unused; public TLS is unprovisioned).
- Stale cross-document statements updated: `README.md` status, `RUNBOOK.md`
  deploy note (CI runs on pushes/PRs; branch protection still **Planned**), and
  threat model wording that listed digest-pinned base images as implemented
  for T18 (only scanner images are digest-pinned; application base images
  remain tags with digest pinning **Planned**).
- No backend, frontend, E2E, CI, container or deployment code defects were found
  in this validation pass.

### Not done in Phase 19 (tracked, not claimed)

- No live GitHub OAuth/App/webhook end-to-end flow, real S3 bucket, public
  host/DNS/TLS/WAF or staging environment was available; those remain
  unverified here and documented as **Planned**/staging follow-ups.
- Branch protection/required-checks enforcement, dependency-review action,
  CodeQL/SARIF upload, secret scanning/push protection, registry publishing,
  image signing/attestation, digest pinning of application/service images and
  automated CD remain **Planned** (need repository admin/registry/credentials).
- Stateful PostgreSQL/Redis container hardening, TLS to datastores, secret
  manager, encrypted offsite backups, centralized log shipping/metrics/
  tracing/alerting and multi-host/autoscaling remain **Planned**.
- Browser validation of the production stack covers the built SPA's
  unauthenticated login route, CSP/security headers and API proxy; the full
  authenticated seeded Playwright suite runs against the isolated stack
  (locally and in CI), not against production Compose.

## Phase 20 - Documentation & repository quality (complete)

### Why / what / how

- **Why:** after Phase 19 verified behaviour, audit the documentation and
  repository hygiene so a new contributor, operator or reviewer can find
  accurate setup, security, deployment, CI and API guidance without stale
  phase notes or broken links.
- **What:** added repository-level contributor/security/editor files, fixed
  broken and missing documentation links, removed stale "future phase"
  wording in current-state docs, updated the agent-skills policy to match the
  installed workflows, and added automated Markdown quality checks.
- **How:** audited every Markdown document under `docs/` plus the root and
  frontend READMEs against the Phase 19 verified state; ran the new
  `backend/tests/unit/test_repo_docs_quality.py` plus the existing config/API
  docs tests. No application code changed.

### Repository quality changes

- Added `CONTRIBUTING.md` (branch/commit conventions, local setup, required
  checks, database/API/docs rules, PR checklist), `SECURITY.md` (private
  vulnerability reporting, safe-testing rules, in/out-of-scope guidance linked
  to the threat model and security architecture) and `.editorconfig`
  (consistent LF/indentation rules).
- Added `backend/tests/unit/test_repo_docs_quality.py`: checks required
  repository documents exist, relative Markdown links resolve, and fenced code
  blocks are balanced across `README.md`, `CONTRIBUTING.md`, `SECURITY.md`,
  `frontend/README.md` and `docs/**/*.md`.
- Fixed two broken relative links in `docs/architecture/overview.md`
  (`adr/...` -> `../adr/...`), and replaced outdated Phase 1 "not built yet"
  rows/scaling notes with the current modular-monolith, worker and Redis/Celery
  topology.
- Updated `README.md` status (Phases 0-19 complete, Phase 20 complete), added
  the new root docs and missing security/architecture links, and recorded that
  no license has been selected yet (owner decision; all rights reserved until a
  `LICENSE` file is added).
- Updated `frontend/README.md` to state that Playwright E2E is wired into CI and
  describe the production-stack smoke scope accurately.
- Updated `docs/security/SKILLS.md` to reflect installed workflows, the current
  `ci-cd-security` review target (`.github/workflows/ci.yml`), Docker checks
  done in Phases 17-19, the real Strix prerequisite (LLM key absent), and the
  threat-model risk register location; removed the personal absolute path.
- Updated `.agents`/skill docs only where statements were stale; no new
  external skill was installed.

### Verification (actually run, 2026-12-26)

```text
backend/tests/unit/test_repo_docs_quality.py      3 passed
marked docs link/fence audit (script)             all 20 Markdown files clean;
                                                  only historical local path removed
backend/tests/unit/test_ci_config.py,
  test_deployment_config.py, test_openapi_docs.py  pass (see pytest output)
```

### Not done in Phase 20 (tracked, not claimed)

- No `LICENSE` file was chosen or added; this needs the repository owner's
  license decision (documented in README as "no license selected").
- No new documentation site generator, hosted docs deployment or changelog
  automation was introduced; Markdown in-repo remains the source of truth.
- Historical phase sections in `DEVELOPMENT_PROGRESS.md` retain their
  at-the-time "Not done in Phase N" lists; they are historical records, not
  current-state claims.

## Phase 21 - Git & GitHub management (complete)

### Why / what / how

- **Why:** confirm the final public repository state matches the verified local
  state, that no secrets or stray local files were committed, and that remote
  CI is green on the delivered commits.
- **What:** audited branch/remote/worktree status, commit conventions, tracked
  files, ignored local artifacts, full-history secret scanning, remote
  repository metadata/open PRs, and GitHub Actions results for the Phase 19/20
  commits. No product code changed.
- **How:** local git/Gitleaks checks plus the public GitHub REST API
  (unauthenticated; `gh` is not installed) on 2026-12-26.

### Verification (actually run, 2026-12-26)

```text
git status --short --branch                 main...origin/main clean, aligned
git ls-files secret-like check              only .env.example and
                                            frontend/.env.example tracked
ignored local artifacts                     .env, .venv, node_modules, caches,
                                            dist/test-results only (gitignored)
recent commit subjects (22 commits)         all Conventional Commits
Gitleaks 8.30.1 full-history detect         22 commits scanned, no leaks found
                                            (exit 0)
remote repository metadata                  public, default branch main,
                                            license: none (documented in README)
open pull requests                          13 Dependabot update PRs, none merged
GitHub Actions run 51960748787 (ec09194)    completed success
GitHub Actions run 51961106659 (1bc0c56)    completed success; all six jobs
                                            (Workflow lint, Backend checks,
                                            Frontend checks, Security scans,
                                            Container build and scan,
                                            Playwright E2E) successful
this Phase 21 commit                        docs-only status/CHANGELOG update
                                            pushed to origin/main; same CI
                                            workflow runs on the push
```

### Remaining external / **Planned** work (unchanged)

- Live GitHub OAuth/App/webhook end-to-end flow, real S3/MinIO integration,
  public host/DNS/TLS/external WAF and a staging environment.
- Branch protection/required checks enforcement, CodeQL/SARIF,
  dependency-review action, secret scanning/push protection (need repository
  admin/token).
- Registry publishing, image signing/attestation, base/service image digest
  pinning, automated CD, stateful PostgreSQL/Redis hardening, TLS to datastores,
  secret manager, encrypted offsite backups, centralized logs/metrics/tracing/
  alerting and multi-host/autoscaling.
- Merging Dependabot PRs remains a repository-owner decision; no dependency PRs
  were merged or auto-merged here.
- Selecting and adding an open-source `LICENSE` file remains an owner decision.

## Security integration

### Threat model

`docs/security/THREAT_MODEL.md`: 24 threats, 9 trust boundaries, risk register
(v1.15, through Phase 19).
Implemented controls: T01 (forged webhook), T02 (login CSRF/state), T03
(session security), T04 (webhook replay), T05 (mass assignment), T06
(backend ANSI/control stripping, bounded evidence, React text rendering and
URL allowlists; nginx static-hosting CSP/security headers and `/metrics` 404
implemented Phase 17), T08 (secret leakage via logs/errors), T09 (tenant
isolation across org/member/repo/run/job/log/investigation/queue/status
endpoints), T10 (pattern-based log secret redaction before storage; evidence
messages use redacted bounded excerpts), T11 (tokens never exposed; frontend
never stores auth data), T12 (health payload disclosure; metrics disabled by
default in production with bearer token when enabled, frontend nginx denies
`/metrics`, only frontend loopback port published), T13 (ingestion/parser/
classifier/comparison/evidence bounds plus worker time limits, retry bounds,
stale recovery and batched purge), T16 (SQL injection by construction), T21
(per-session HMAC CSRF header required on cookie-authenticated mutations;
frontend memory-only token), T22 (installation hijacking), T23
(broker/task-input hardening: JSON-only broker, no result backend, loopback/
internal password-protected Redis, durable job row required before a worker
task can act, no secrets/exception details in job errors), T24 (structured
redacted logs, bounded metrics labels/cardinality, validated task correlation,
production-protected `/metrics`), T07 (append-only `audit_logs` rows committed
atomically for auth, membership, repository monitoring, GitHub installation,
workflow/log and investigation transitions; worker/recovery events have system
actor; admin-only tenant-scoped audit read endpoint; no update/delete route;
runtime DB role has `audit_logs` UPDATE/DELETE/TRUNCATE revoked and
`alembic_version` writes revoked; retention/purge and owner-role immutability
remain gaps), T14 mitigated by design (no archive extraction; local storage
path guards), T15 implemented with residual gaps (per-IP fixed-window
Redis-backed rate limits on auth/webhook/mutation/read buckets with bounded
in-process fallback + body caps + webhook HMAC + post-commit queue handoff;
production Compose sets `RATE_LIMIT_TRUSTED_PROXY_HOPS=1` for bundled nginx;
no edge/WAF or per-tenant quotas), T17 implemented with residual gaps
(lockfiles, CI pip-audit/npm audit/Bandit/Semgrep/Gitleaks, Trivy scans/SBOM,
Dependabot, SHA-pinned Actions, read-only workflow; branch protection,
dependency-review/CodeQL and image signing/digest pinning planned), T18
implemented with residual gaps (multi-stage non-root images, `pip` removed
from runtime, patched nginx 1.30.9 image, read-only rootfs, `cap_drop: ALL`,
`no-new-privileges`, no socket/bind mounts, internal-only Postgres/Redis,
least-privilege runtime DB role, frontend CSP, CI Trivy scan/SBOM; image
signing/digest pinning, PostgreSQL/Redis container hardening, TLS to
datastores, secret manager, offsite backups planned), T19 partial (deterministic
parser/classifier/comparison/evidence/hypotheses treat log text as data;
hypothesis descriptions never echo excerpts; LLM adapter not built).

### Baseline scans

```text
$ uv run --with pip-audit pip-audit
No known vulnerabilities found

$ uvx bandit -r app -f json
errors: 0
results: 0

$ (cd frontend && npm audit --audit-level=high)
found 0 vulnerabilities
```

Phase 18 baseline scans (all run locally on 2026-12-26):

```text
Gitleaks 8.30.1 full history          no leaks found (narrow fixture allowlist)
Semgrep 1.189.0                       0 findings (126 files / 261 rules)
Trivy 0.77.0 HIGH/CRITICAL images     cifi-backend:ci-test clean, cifi-frontend:ci-test clean
Trivy CycloneDX SBOM                  generated (backend spec 1.7, 153 components)
```

Container image scanning is now wired into CI (`Container build and scan`) and
was run locally with the digest-pinned Trivy image. Image signing, digest
pinning and registry publishing remain **Planned**. Container hardening was
verified with `docker inspect`, HTTP probes and database privilege probes (see
`docs/deployment/README.md`).

## Known issues

1. **Starlette deprecation warning** during tests:
   `Using httpx with starlette.testclient is deprecated; install httpx2 instead.`
   Comes from the installed FastAPI/Starlette combination, not project code.
2. `gh` CLI is missing; only needed for GitHub App setup.
3. Home-directory git repo contains this project as an untracked directory.
4. `pytest` collection of DB tests requires `TEST_DATABASE_URL`; without it
   those tests are skipped (by design).
5. The frontend requires Node 24/npm 11 locally. Playwright E2E runs locally
   with `npm run test:e2e` (requires Compose PostgreSQL/Redis and Playwright
   Chromium).
6. Production deployment was verified with a temporary fake `.env.production`
   and torn down afterwards; no public host/TLS certificate or real GitHub
   OAuth/App credentials exist locally, so live GitHub webhook -> worker ->
   report on the production stack has not been exercised.
7. Dockerfile and Compose base images are version-pinned tags but not
   digest-pinned; CI builds and scans both app images with Trivy and uploads
   CycloneDX SBOMs, but image signing/digest pinning and registry publishing
   remain **Planned**. Branch protection and required-check enforcement require
   repository admin settings and are **Planned**; remote CI itself was observed
   successful on `5436c56` (run `51959969503`).

## Technical debt

| Item | Why acceptable now | When |
|---|---|---|
| Branch protection, CodeQL/code-scanning, dependency-review action, secret scanning/push protection not configured | Requires repository admin settings/tokens unavailable locally; workflow/scanning/Dependabot are implemented and documented; protection example in `docs/ci-cd/README.md` | Repository settings |
| No registry push, image signing/attestation or digest pinning of base/service images | CI builds/scans images and uploads SBOMs without registry credentials; signing/digest promotion needs a registry and key/OIDC setup | Future CD |
| No `import-linter` boundary enforcement | Modules still small | Phase 12+ |
| Rate limits are per-IP; no edge/WAF or per-tenant task quota | Auth/webhook/mutation/read buckets are covered by Redis-backed per-IP limits with in-process fallback; production nginx hop is configured; NAT clients share budgets and authenticated members can still enqueue bounded work up to the request rate | Post-15 / deployment hardening |
| Audit logs have no automated retention/purge; owner role can alter rows | Rows are insert-only by application behaviour, tenant-scoped for admin reads, bounded/sanitised, and the `cifi_app` runtime DB role has UPDATE/DELETE/TRUNCATE revoked; the migration/owner role still owns the table and purge is not scheduled | Post-15 / continuous |
| No centralized log shipping/retention, tracing or error-tracking SDK | Structured/redacted logs go to stdout with `request_id` correlation; aggregation/retention depends on the deployment log platform. No OpenTelemetry/Sentry collector or credentials exist locally | Deployment platform |
| Metrics are per process; no worker HTTP metrics endpoint | API `/metrics` is bounded and production-protected; Celery worker outcomes are visible via correlated structured logs (and the API-process metric for inline runs) | Future |
| `/metrics` is not covered by `/api/v1` rate limits | Disabled by default in production and bearer-token protected when enabled; frontend nginx returns 404 and only frontend loopback port is published; external TLS proxy/ingress must also block it | Deployment/ingress |
| Webhook metadata ingestion is synchronous | Investigation execution is handed off to the queue after commit in Celery mode; per-IP webhook rate limit bounds request bursts | Continuous |
| Installation token cache is per process | Each API/worker process mints its own token; acceptable at current scale | Multi-host scaling |
| S3 adapter tested with a fake client only | No live object-storage credentials/service locally; image includes S3 extra and production Compose shares `log_data` volume for single-host | Staging/multi-host |
| Redaction is pattern-based | Unknown/bespoke secrets can be missed; ruleset versioned | Continuous, documented |
| Parsed log signals are computed on demand | No persisted parse output yet; bounded CPU per request; evidence excerpts are persisted from parsed signals | Continuous, documented |
| Evidence excerpts stored in PostgreSQL | **Phase 15 review:** bounded (<=500 chars), control-stripped, built only from redacted stored-log excerpts, tenant-scoped via report access; retention follows report/run lifecycle (no separate evidence TTL yet) | Continuous, documented |
| Optional LLM explanation adapter not built | Deterministic engine is fully functional; no LLM dependency/credential needed | Opt-in future |
| Historical comparison parses baseline logs within a worker attempt | Bounded to 3 baselines x 50 jobs x 20 logs; subject to task soft/hard time limits | Continuous, documented |
| Inline synchronous investigate endpoint remains | Manual fallback for local development; production requires `ORCHESTRATION_BACKEND=celery` (Compose sets it) | Continuous, documented |
| Live GitHub webhook -> worker -> report not run end to end | Integration tests use fake HTTP transports; Playwright E2E verifies a seeded queued investigation completed by a real Celery worker on isolated Redis; real credentials unavailable | Staging |
| Local log storage is single-host only | Shared `log_data` volume between API/worker on one host; multi-host requires S3 or shared volume | Multi-host |
| Browser E2E runs in CI only against the isolated seeded stack, not production Compose | CI `Playwright E2E` job uses PostgreSQL/Redis services, `cifi_e2e`, Chromium and a real Celery worker; production stack smoke-tested separately with a Playwright/Chromium login + CSP check locally (Phase 17/19) | Continuous |
| Image signing/digest pinning/registry publishing not done; PostgreSQL/Redis containers not fully hardened; no TLS to datastores; no secret manager/offsite backup automation; no public TLS proxy/WAF | CI builds/scans app images with Trivy and uploads CycloneDX SBOMs (0 fixable HIGH/CRITICAL locally); app containers are non-root/read-only/cap_drop ALL/no-new-privileges with internal datastores and least-privilege DB role; host `.env.production` is `0600`; no registry/key/secret manager/TLS cert/offsite storage credentials available locally | Continuous / production hardening |
| API reference JSON examples are hand-written | OpenAPI snapshot and schema/path drift tests guard routes; examples mirror tested responses but are not separately schema-validated | Continuous |
| No live GitHub execution of every curl example | OAuth/App credentials unavailable locally; routes/schemas are covered by integration tests with fakes | Staging |

## Outstanding decisions

1. **Log storage backend** - **decided**: local filesystem for development and
   single-host Compose (shared `log_data` volume), S3-compatible object storage
   for multi-host production (`LOG_STORAGE_BACKEND=s3`).
2. **Session/auth strategy** - **decided**: server-side opaque sessions
   (revocable, hashed at rest) + GitHub OAuth; GitHub user tokens encrypted at
   rest, never in browser storage.
3. **Celery topology** - **decided**: single default queue (`investigations`,
   configurable via `CELERY_TASK_QUEUE`) with explicit task routes for all
   three task classes; split/priority queues deferred until load requires it.
4. **LLM provider adapter** - optional; deterministic engine authoritative
   (Phase 10+).
5. **Retention defaults** - **decided**: 30 days (`LOG_RETENTION_DAYS`),
   configurable; purge scheduling is enabled with workers in Phase 11.
6. **Frontend/CSRF strategy** - **decided**: React 19 + TypeScript + Vite
   SPA; stateless per-session HMAC `X-CSRF-Token` header kept only in frontend
   module memory; `SameSite=Lax` remains defence in depth
   (`docs/adr/0005-frontend-and-csrf.md`).
7. **Deployment topology** - **decided**: single-host Docker Compose reference
   (`docker-compose.prod.yml`) with unprivileged nginx serving the SPA and
   proxying the API, internal-only PostgreSQL/Redis, one-shot migrations and a
   least-privilege `cifi_app` runtime role; external TLS terminates at a
   proxy/ingress not provisioned here. Trivy scanning/SBOM and image promotion
   checks are implemented in CI; multi-host/Kubernetes, managed datastores,
   secret manager, registry publishing/signing, image digest pinning and
   offsite backup automation remain **Planned**.

## Next implementation task

All planned phases (0-21) are complete. Follow-ups are tracked in the technical
debt, known issues and **Planned** lists above; none require further local code
changes without external credentials, a staging host, repository-admin access
or an owner decision (license, dependency PR merges, public deployment).
