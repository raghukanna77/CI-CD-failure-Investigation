# Changelog

All notable changes to this project are documented here.
Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- FastAPI backend foundation with application factory and lifespan.
- Environment-based configuration via pydantic-settings, with `SecretStr`
  database URL and secret-safe validation errors.
- SQLAlchemy 2.0 engine/session factories and declarative base with a stable
  constraint naming convention.
- Alembic baseline migration; the URL is injected from validated settings.
- `GET /health` (liveness) and `GET /health/ready` (database readiness).
- Centralised error envelope; unhandled exceptions never leak internals.
- Domain schema (18 tables) covering identity/tenancy, GitHub installations,
  workflow runs/jobs/steps/logs, webhook deliveries, audit logs, investigation
  jobs/reports, classifications, evidence, hypotheses and comparisons.
- Tenant-scoped repository queries (`organizations`, `github_repositories`)
  that filter by the acting user's membership.
- HTTP hardening: security headers, production HSTS, CSP, `X-Request-ID`
  validation/echo/logging, request body size limit (413), deny-by-default CORS,
  docs disabled in production by default (`DOCS_ENABLED` override).
- GitHub OAuth login with single-use state, server-side hashed sessions,
  logout revocation and login rotation.
- Organisation membership RBAC (`viewer`/`developer`/`admin`/`owner`) with
  tenant-scoped organisation, member and repository endpoints; cross-tenant
  lookups return 404 and request schemas forbid mass assignment.
- GitHub App integration: RS256 App JWT, cached short-lived installation
  tokens, bounded retries with backoff, fail-fast rate-limit handling,
  paginated repository sync, installation start/callback/sync/unlink endpoints,
  ownership verification via GitHub user installations, single-use state bound
  to user and organisation, suspended installation handling.
- GitHub user OAuth tokens encrypted at rest (Fernet key derived from
  `SECRET_KEY`) and cleared on session revocation.
- GitHub webhook ingestion at `POST /api/v1/webhooks/github`: fail-closed when
  `GITHUB_WEBHOOK_SECRET` is unset, HMAC-SHA256 verification over raw body in
  constant time, body cap, strict header/content-type/JSON validation,
  delivery-ID idempotency, transaction-safe handling, and event handlers for
  `installation`, `installation_repositories`, `workflow_run`, `workflow_job`
  and `ping`; unknown events recorded as ignored.
- Workflow run/job/step retrieval: pull sync from GitHub
  (`POST /repositories/{id}/runs/sync`), tenant-scoped run list/detail endpoints
  with bounded pagination, shared idempotent ingestion with webhooks, and
  `404` mapping for missing GitHub resources.
- Log retrieval, storage and redaction: bounded streaming job log download
  (redirect followed without forwarding the installation token, HTTPS-only
  redirect), ANSI/control/bidi stripping, pattern-based secret redaction before
  storage with `redaction_version`, local (`0600`, atomic) and S3-compatible
  storage backends, SHA-256/size/expiry metadata in PostgreSQL, redacted log
  read endpoint with response cap and expiry handling, oversized log rejection,
  per-run failed-job log fetching and retention purge service.
- Deterministic log normalisation and parsing (`app/parsing/logs.py`):
  GitHub timestamp prefixes normalised to UTC, Actions markers
  (`##[group]`, `##[error]`, `##[warning]`, `##[endgroup]`, ...) handled with
  nested section tracking, bounded line/line-length/signal caps, and structured
  signal extraction (test failures, build/compile errors, Python exceptions and
  stack traces, dependency/network/auth/command errors, timeouts, OOM, exit
  codes, cancellations). `##[add-mask]` payloads are never parsed or echoed.
- Parsed-log analysis endpoint
  (`GET /repositories/{id}/jobs/{job_id}/log/analysis`, viewer role, tenant
  scoped, expiry `410`) returning sections, counts, exit codes and
  line-anchored signals from the stored redacted artifact.
- Deterministic failure classification (`app/analysis/classification.py`):
  maps parsed signals and run/job metadata to all `FailureCategory` values with
  confidence, stable rule ids, precedence/tie-breaking, bounded confidence
  (<=0.95), honest `unknown` results for generic/missing/cancelled logs, and
  metadata-only timeout/startup-failure/cancellation observations. Adds
  `lint_error` parser signals and anchors `FAILED` test matching to line start.
- Investigation classification persistence and endpoints:
  `POST/GET /repositories/{id}/runs/{run_id}/investigation` (developer trigger,
  viewer read, optional `force`) storing `investigation_jobs`,
  `investigation_reports` and ranked `failure_classifications` with tenant
  scoping, idempotency and expired-log handling.
- Historical comparison (`app/analysis/comparison.py`,
  `app/services/comparisons.py`): deterministic comparison of the target run
  against earlier completed runs of the same workflow — `previous_success`,
  `previous_failure` and `same_branch_success` (deduplicated) — with bounded
  baseline selection, conclusion/job/step/duration/signal-kind deltas,
  explicit no-baseline result and logged-limitation handling (missing, expired,
  unreadable, truncated, capped). Summaries/details never include log excerpts
  or storage keys. Comparisons are persisted in `historical_comparisons` inside
  the investigation transaction and returned in the report response; forced
  reclassification replaces them.
- Evidence and root-cause hypotheses (`app/analysis/hypotheses.py`):
  deterministic, bounded evidence drafts from redacted log excerpts, metadata
  conclusions, failed workflow steps and comparison duration anomalies;
  ranked hypotheses matched to classifications with uncertainty notes,
  recommended next steps and `hypothesis_evidence` links. Persisted in
  `evidence_items`/`root_cause_hypotheses`/`hypothesis_evidence` in the
  investigation transaction (replaced on forced reclassification) and returned
  by the investigation endpoint. No LLM is used; `unknown` stays honest and
  hypothesis descriptions never echo excerpts.
- Unit and integration tests (388 passing with a real test database),
  including schema constraint, cascade, tenant-isolation, auth, RBAC,
  GitHub App, webhook signature/ingestion, HTTP client, crypto, redaction,
  log storage, log parser, failure classifier, historical comparison,
  evidence/hypotheses, workflow API, investigation API, comparison API,
  evidence API and OpenAPI secret-schema tests.
- Docker Compose PostgreSQL 16 service bound to loopback.
- Reviewed agent skills installed (`.agents/skills/`, `skills-lock.json`).
- Architecture overview, database design, ADRs, threat model and skill
  verification record.

- Investigation orchestration (Phase 11): Celery 5.7 + Redis 7 broker
  (redis-py 6.4 client; broker only, no result backend), durable PostgreSQL-backed `investigation_jobs`
  lifecycle (`pending`/`queued`/`running`/`completed`/`failed`; attempts,
  `failure_count`; safe error codes), idempotent enqueue/force/retry and worker
  locks, exponential bounded retries, soft/hard task limits, stale-job
  recovery, scheduled batched expired-log purge, webhook auto-enqueue for
  monitored failed runs, post-commit task publication with `queue_unavailable`
  recovery, and queue/status API endpoints with RBAC and tenant scoping.
- Migration `8b6f4c2a91d3` adds `investigation_jobs.failure_count`.
- Docker Compose Redis 7 service (loopback, password, AOF, healthcheck, named
  volume) and orchestration settings in `.env.example`.
- Unit/integration tests for orchestration configuration, dispatcher, tasks,
  job state machine, API, webhook auto-enqueue, purge and recovery.

- Frontend application (Phase 12) in `frontend/`: React 19 + TypeScript + Vite
  SPA with GitHub sign-in entry point, organization/repository views with
  monitoring toggle and role-gated controls, workflow run list/detail,
  job/step display, redacted log viewer, deterministic log-signal analysis,
  investigation report (classification, historical comparison, evidence,
  ranked hypotheses with linked/contradicting evidence and uncertainty),
  queued investigation status polling, manual queue/retry with inline fallback
  when no task queue is configured, GitHub App install/sync/unlink page and
  member role management. Safe text rendering only (no
  `dangerouslySetInnerHTML`), allowlisted external URLs, memory-only CSRF
  header with one refresh/retry on `csrf_failed`, no auth data in browser
  storage.
- Frontend tooling: typed fetch client mirroring backend schemas, custom
  responsive CSS, TypeScript `tsc --noEmit`, ESLint, Vitest + Testing Library
  tests, Vite production build and dev proxy for `/api` and `/health`.
- Stateless CSRF protection for cookie-authenticated mutations: per-session
  HMAC token delivered in the `X-CSRF-Token` header of `GET
  /api/v1/auth/csrf` (no-store), enforced in ASGI middleware in constant time
  for unsafe methods when a session cookie is present (`403 csrf_failed`),
  with the HMAC-authenticated webhook exempt; CORS exposes `X-CSRF-Token`.
- Backend CSRF tests (token issuance, missing/wrong token rejection, safe GET
  allowance, valid token acceptance, webhook exemption) and frontend tests
  (API client CSRF retry/error parsing, URL allowlists, unauthenticated login,
  repository toggle with CSRF header, viewer read-only controls, queue to
  inline fallback, escaped log/evidence rendering, log signal analysis, stored
  log viewing, viewer report rendering); 454 backend tests and 12 frontend
  tests passing.

- API reference (Phase 13) at `docs/api/README.md`: authentication/session and
  CSRF flow, role and tenant rules, error envelope and error-code/status
  table, limits, per-endpoint reference for health, auth, organisations,
  members, repositories, GitHub App, workflow runs/jobs/logs, investigations
  and webhooks, request/response examples, job lifecycle and end-to-end curl
  examples.
- Committed OpenAPI 3.1 snapshot `docs/api/openapi.json` (28 paths) and
  deterministic exporter `backend/scripts/export_openapi.py`.
- OpenAPI metadata: API description covering auth/CSRF/errors, tag
  descriptions, redirect status/response documentation for OAuth login,
  OAuth callback and GitHub App install callback, and endpoint descriptions
  for logout, the queue-less webhook contract and inline/queued investigation
  paths.
- `backend/tests/unit/test_openapi_docs.py` verifies the committed snapshot
  matches the live application schema, every OpenAPI path is present in the API
  reference, operation IDs are unique with summaries and known tags, redirect
  endpoints document `302`, and key contract topics remain documented.

- Playwright browser E2E suite (Phase 14): `frontend/e2e/app.spec.ts` with
  `frontend/playwright.config.ts`, `frontend/e2e/run-e2e.mjs` isolated-stack
  orchestrator, `frontend/tsconfig.e2e.json`, and
  `backend/scripts/seed_e2e.py` seeder. The runner creates/migrates/seeds a
  dedicated `cifi_e2e` database (refusing names not ending in `_e2e`/`_test`)
  using the real deterministic engine, starts uvicorn in Celery mode, a real
  Celery worker on an isolated queue, and Vite, then runs Chromium specs using
  seeded server-side sessions (no production auth bypass). Covers
  unauthenticated redirect, CSRF-protected monitoring toggle, run list filter,
  report/comparison/log rendering, hostile log markup kept as literal text and
  no script execution, queued investigation driven to completion by the real
  worker, viewer read-only gating, sign-out, and absence of auth data in web
  storage. Traces/screenshots and diagnostics are retained on failure under
  gitignored paths; `npm run test:e2e` / `test:e2e:headed` scripts added.

### Security

- `.env` is git-ignored and created with mode `600`.
- Validation errors and settings representations do not expose credentials.
- Health responses expose no infrastructure details.
- `pytest` upgraded to 9.2.0 (fixes `PYSEC-2026-1845`); `pip-audit` clean.
- Server-side sessions with SHA-256-hashed tokens, `HttpOnly`/`SameSite=Lax`
  cookies, expiry and revocation; OAuth state CSRF protection.
- GitHub App private key and tokens never exposed in responses or logs;
  installation hijacking prevented by user-access verification and
  user/organisation-bound single-use state.
- `cryptography` upgraded to 50.0.2 after `pip-audit` advisories in 46.0.7 and
  49.0.0; `pip-audit` clean; `bandit` clean.
- Webhook requests are authenticated with HMAC-SHA256 over the exact raw body
  and constant-time comparison; missing/wrong signatures return `401`, and the
  endpoint never logs secrets, signatures or payloads; non-finite JSON numbers
  are rejected.
- Logs are sanitised and redacted before storage; oversized downloads are
  rejected, response content is capped, storage keys are server-generated and
  never returned, local storage rejects path traversal/symlink escape, and
  stored log reads return `410` after expiry. Secret detection is
  pattern-based and documented as best-effort.
- Deterministic classification treats log text as data only (no execution, no
  LLM); explanations, hypothesis descriptions and next steps never echo log
  excerpts; evidence messages are control-stripped, bounded (<=500 chars)
  redacted excerpts from stored logs or deterministic metadata; report
  responses contain no storage keys or raw log content.
- Worker tasks accept only identifiers/flags, require a pre-existing durable
  job row in a queued/running state (`not_queued` otherwise), never store
  broker/exception details in job errors, and never re-run a completed job on
  broker redelivery (even with `force`); only a manual forced synchronous
  request may rerun a completed job.
- Redis is password-protected and bound to loopback in local Compose, uses
  JSON-only serialization with no result backend, and Celery rejects eager mode
  and missing `REDIS_URL` in production; Redis URLs are `SecretStr` with
  scheme/host/port validation and hidden errors.
- Per-session CSRF header enforced for cookie-authenticated mutations; the
  token is derived from the session and `SECRET_KEY`, kept only in frontend
  module memory, and never in browser storage. Frontend renders all log,
  evidence and report content as escaped text and allowlists external URLs.
- Fixed-window per-IP rate limiting on auth/webhook/mutation/read API buckets
  (`429 rate_limited` + `Retry-After`), Redis-backed when `REDIS_URL` is set
  with bounded in-process fallback; spoofable `X-Forwarded-For` ignored unless
  `RATE_LIMIT_TRUSTED_PROXY_HOPS` is set; production rejects disabled limits.
- Append-only audit events with bounded sanitised context and actor/IP
  attribution for auth, membership, repository, GitHub installation, workflow/
  log and investigation transitions, plus an admin-only tenant-scoped read
  endpoint.
- **Open:** edge/WAF DDoS protection, per-tenant task quotas, audit-log
  retention/purge and DB-level append-only grants, CI scanning, static-hosting
  CSP/security headers and container images; tracked in
  `docs/security/THREAT_MODEL.md`.

### Known limitations

- Frontend production static hosting (and its CSP/security headers) is not
  set up yet (Phase 17); local development uses the Vite dev server/proxy.
  Playwright E2E covers the local seeded stack (no live GitHub OAuth/App);
  background workers require Redis and separate Celery worker/beat processes
  once `ORCHESTRATION_BACKEND=celery` is enabled.
- Parsed log signals are computed on demand; bounded redacted evidence
  excerpts are persisted in `evidence_items` and share the report/run
  lifecycle.
- Inline mode still runs classification, comparison and evidence/hypotheses
  synchronously on the request; Celery mode offloads investigation execution
  to workers with bounded retries/time limits (baseline comparison remains
  bounded to metadata and signal-kind deltas, no semantic log similarity).
- Webhook metadata ingestion remains synchronous; investigation tasks are
  published after commit when Celery is enabled and the repository is
  monitored. Per-IP rate limits are implemented (Phase 15); no edge/WAF layer
  or per-tenant task quotas yet.
- Audit logs are append-only by application behaviour with no automated
  retention/purge or DB-level append-only grant yet; audit rows can include
  resolved client IP and User-Agent, visible only to organisation admins/
  owners via the tenant-scoped read endpoint (organisation-less login/logout
  events are not shown there).
- S3 storage is verified with a fake client only; live object-storage testing
  and deployment wiring arrive in Phase 17. Expired-log purge runs on the
  Celery Beat schedule (or via the service function).
- Real Celery worker smoke-tested with local Redis for publish/consume/execute
  (missing-run task); full GitHub -> webhook -> worker -> report has not been
  run without real GitHub credentials. No dedicated worker/beat containers
  yet (Phase 17).

### Phase 15 - security hardening (rate limiting and audit logging)

- Fixed-window rate limiting (`RateLimitMiddleware`) for auth endpoints,
  GitHub webhooks, and mutating/read API requests under `/api/v1`; returns
  `429 rate_limited` with `Retry-After`, `X-RateLimit-Limit` and
  `X-RateLimit-Remaining: 0` while preserving request id, security and CORS
  headers. Buckets are keyed by HMAC/SHA-256 digests of the resolved client
  IP (never raw IPs or session cookies), `X-Forwarded-For` is ignored unless
  `RATE_LIMIT_TRUSTED_PROXY_HOPS` is configured, and Redis backs shared
  counters when `REDIS_URL` is set (bounded in-process fallback for local/test
  and on backend errors; production rejects disabled limiting).
- Append-only audit logging via `app/services/audit.py` with bounded,
  sanitised context and proxy-aware IP/User-Agent attribution. Events cover
  login/logout, membership role changes/removals, repository monitoring
  updates, GitHub installation flow/link/sync/unlink, workflow sync/log
  fetch/read/analysis, and investigation inline/queued/completed/failed/
  requeued transitions (worker/recovery as system events). Rows commit
  atomically with the action they describe and never contain raw logs,
  session cookies, OAuth tokens or secrets.
- Tenant-scoped admin audit read endpoint
  `GET /api/v1/organizations/{organization_id}/audit-logs` (newest first,
  `limit` 1-100, viewer/developer `403`, cross-tenant `404`; organisation-less
  auth events are not listed).
- Configuration: `RATE_LIMIT_ENABLED`, `RATE_LIMIT_WINDOW_SECONDS`,
  `RATE_LIMIT_AUTH_REQUESTS`, `RATE_LIMIT_MUTATION_REQUESTS`,
  `RATE_LIMIT_READ_REQUESTS`, `RATE_LIMIT_WEBHOOK_REQUESTS`,
  `RATE_LIMIT_TRUSTED_PROXY_HOPS`, `RATE_LIMIT_KEY_PREFIX` documented in
  `.env.example`; production validation requires limiting enabled and a valid
  prefix.
- API reference/OpenAPI snapshot updated (29 paths) with `429 rate_limited`,
  rate-limit buckets/headers and the audit endpoint.
- Security docs updated: threat model v1.11 (T01/T07/T15 now implemented with
  residual risks; T08/T09/T13 notes; remaining gaps such as audit retention,
  DB-level append-only grants, per-tenant quotas and edge/WAF) and security
  architecture v1.10 (new rate limiting and audit sections, tests and gaps).
- Tests added: `tests/unit/test_rate_limit.py`, `tests/unit/test_audit.py`,
  `tests/integration/test_rate_limit_middleware.py`,
  `tests/integration/test_audit_api.py`, worker audit assertion in
  `tests/integration/test_orchestration_jobs.py`, config/OpenAPI doc checks.
- No database migration required (`audit_logs` existed since Phase 2).

### Phase 16 - observability (structured logs, metrics and task correlation)

- Structured logging (`app/core/logging.py`): `log_event` structured fields,
  allowlisted field names, sensitive-key redaction, recursive bounded
  sanitisation (depth/size), control-character stripping, value/message
  truncation and pattern-based secret redaction for messages, fields and
  exception text; local text output also redacts secret shapes.
- Request observability middleware (`RequestObservabilityMiddleware`): one
  structured `http.request.completed` access event and bounded HTTP metrics
  per request using normalised method, matched route template (or
  `unmatched`) and status code; health probes and `/metrics` scrapes are
  skipped; query strings, headers, IPs, user ids and tenant ids are never
  logged or labelled.
- Dependency-free, thread-safe, bounded Prometheus text registry
  (`app/core/metrics.py`) with counters, gauges and histograms; fixed label
  enums and per-metric series caps (overflow folds into `other`).
- `GET /metrics` endpoint (`app/api/metrics.py`): enabled in development/test
  by default; disabled in production unless `METRICS_ENABLED=true` and
  `METRICS_BEARER_TOKEN` (16-256 chars, `SecretStr`, validated without
  echoing) are configured; bearer token compared as SHA-256 digests in
  constant time; `Cache-Control: no-store`.
- Instrumentation for HTTP requests (count/duration/in-flight), rate-limit
  rejections and limiter backend errors, readiness outcomes, webhook outcomes
  (normalised event/outcome), investigation outcomes (inline/worker) and
  purged log counts.
- Celery correlation: dispatcher propagates the request id in task `headers`;
  task wrappers bind it (falling back to the Celery task id) and emit
  structured start/finish/retry events with safe ids, outcome enums, counts
  and durations; worker logging uses the same formatter.
- Configuration: `METRICS_ENABLED`, `METRICS_BEARER_TOKEN` documented in
  `.env.example`; production validation rejects enabling metrics without a
  token and invalid token formats.
- API reference/OpenAPI snapshot updated (30 paths) with `/metrics` and
  observability notes.
- Docs: ADR-0006 (observability decision/alternatives), architecture overview
  logging/metrics/worker correlation, threat model v1.12 (T08/T12 updates, new
  T24 metrics/log telemetry exposure, remaining gaps) and security
  architecture v1.11 (new observability section, middleware order, tests,
  gaps).
- Tests added: `tests/unit/test_logging.py`, `tests/unit/test_metrics.py`,
  `tests/integration/test_observability_api.py`, additions to
  `tests/unit/test_config.py`, `tests/unit/test_orchestration.py`,
  `tests/integration/test_webhooks.py` and
  `tests/integration/test_orchestration_jobs.py`.
- No database migration required.

### Phase 17 - Dockerization and deployment

- Multi-stage `backend/Dockerfile` (locked `uv sync --frozen --no-dev --extra s3`,
  Python 3.13 slim runtime, non-root uid `10001`, no build tools, no `.env`
  in build context, uvicorn `--no-proxy-headers`) shared by API, Celery worker,
  Beat and migration job; multi-stage `frontend/Dockerfile` (`npm ci` build,
  `nginxinc/nginx-unprivileged:1.27-alpine` runtime on port 8080).
- `docker-compose.prod.yml` single-host stack with `postgres`, `redis`,
  one-shot `migrate` (`alembic upgrade head`) and `db-init`, `api`, `worker`,
  `beat` and `frontend`. App containers use `read_only: true`, tmpfs `/tmp`,
  `cap_drop: ALL`, `no-new-privileges:true`, no privileged mode, no Docker
  socket and no host bind mounts. PostgreSQL/Redis publish no host ports;
  only frontend is published on `127.0.0.1:8080` by default. Service
  environment defaults to `.env.production` (override `APP_ENV_FILE`), with
  owner DB credentials restricted to postgres/migrate/db-init and API/worker/
  beat connecting via `DATABASE_URL` for `APP_DB_USER`; production settings
  (`ENVIRONMENT=production`, `ORCHESTRATION_BACKEND=celery`,
  `RATE_LIMIT_ENABLED=true`, `RATE_LIMIT_TRUSTED_PROXY_HOPS=1`) are set.
- Least-privilege runtime database role
  (`infrastructure/postgres/init-runtime-role.sql`): `cifi_app` receives DML
  only; `CREATE` on `public`, `alembic_version` writes and `audit_logs`
  UPDATE/DELETE/TRUNCATE are revoked; idempotent `db-init` reruns after
  migrations.
- Static frontend origin (`frontend/nginx.conf`): SPA fallback, same-origin
  `/api` and `/health` proxying, `client_max_body_size 1m`, `server_tokens
  off`, `/metrics` always `404`, and CSP `default-src 'self'` plus
  `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`,
  `Permissions-Policy` and `Cross-Origin-Opener-Policy` headers.
- Deployment documentation: `docs/deployment/README.md` (topology,
  configuration, TLS/reverse-proxy/ingress and `/metrics` guidance, verified
  checks, explicit **Planned** gaps) and `docs/deployment/RUNBOOK.md`
  (deploy/update/rollback, backup/restore, Redis/PostgreSQL outage, secret
  rotation, logs/metrics, worker scaling, incident checklist); `.env.example`
  documents production runtime-role and Compose variables.
- Tests: `backend/tests/unit/test_deployment_config.py` guards Dockerfiles,
  nginx CSP/`/metrics` denial, Compose hardening/internal ports/runtime role,
  SQL grants, env example and deployment docs.
- Dependencies: added explicit `packaging>=24,<27` (already in `uv.lock` for
  pytest; now present in the runtime image) and rebuilt lockfile.
- Security docs updated: threat model v1.13 (T18 container privilege now
  implemented with residual gaps; T06/T07/T12/T15 updated; Trivy/digest
  pinning, stateful container hardening, secret manager, TLS to datastores,
  encrypted offsite backups still **Planned**), security architecture v1.12
  (new deployment/container hardening section and verification record).
- No database migration required.

### Phase 18 - CI/CD

- GitHub Actions workflow (`.github/workflows/ci.yml`) with six checks:
  `Workflow lint` (actionlint), `Backend checks` (PostgreSQL 16 + Redis 7
  services, `uv sync --frozen --extra s3`, Ruff format/lint, mypy, Alembic
  upgrade/check, OpenAPI drift diff, full pytest), `Frontend checks` (Node 24,
  `npm ci`, typecheck, ESLint, Vitest, production build, `npm audit
  --audit-level=high`), `Security scans` (Gitleaks over full history, Semgrep
  `p/python`/`p/secrets`/`p/typescript`, Bandit 1.9.4, pip-audit 2.10.1),
  `Container build and scan` (Buildx builds both images, Trivy CycloneDX SBOMs
  uploaded for 14 days, Trivy fails on fixable HIGH/CRITICAL findings) and
  `Playwright E2E` (isolated seeded `cifi_e2e` stack with a real Celery
  worker; failure diagnostics exclude `.tmp/fixtures.json`).
- Workflow security: least-privilege `permissions: contents: read`, no
  `pull_request_target`, `persist-credentials: false` on every checkout,
  concurrency groups cancelling superseded PR runs, all third-party Actions
  pinned to full commit SHAs with version comments, scanner images pinned by
  digest. Triggers: pushes/PRs to `main`, weekly Monday 03:17 UTC schedule and
  `workflow_dispatch`. No repository secrets, registry pushes or signing.
- `.github/dependabot.yml`: weekly grouped minor/patch updates for `uv`
  (`/backend`), `npm` (`/frontend`), `github-actions` (`/`), Docker
  (`/backend`, `/frontend`) and Docker Compose (`/`), max 5 open PRs each.
- Security scan fixes: `.gitleaks.toml` (default ruleset plus a narrow
  `AND`/line-scoped allowlist for the exact fake credential fixtures in
  `backend/tests/unit/test_redaction.py`, historical
  `frontend/e2e/run-e2e.mjs`, and one historical duplicated fixture line in
  `backend/tests/unit/test_ci_config.py` caught by the first CI run and
  removed in a follow-up commit); E2E runner now generates a random per-run
  `SECRET_KEY`; `backend/scripts/seed_e2e.py` replaced dynamic f-string SQL
  with validated/trusted `exec_driver_sql` (Semgrep 0 findings).
- Image hardening to start the container gate clean: `backend/Dockerfile`
  removes `pip` and its vendored packages from the runtime image;
  `frontend/Dockerfile` moves to `nginxinc/nginx-unprivileged:1.30.6-alpine`,
  removes unused nginx modules (`xslt`, `geoip`, `image-filter`, `njs`),
  unpins nginx from the APK world file and applies Alpine upgrades at build
  time (nginx 1.30.9), keeping `USER 101`. Trivy reports 0 fixable
  HIGH/CRITICAL findings for both images.
- Remote verification: first GitHub Actions run (51952583196) passed five jobs
  and failed Gitleaks on a duplicated fake fixture literal in
  `test_ci_config.py`; follow-up commit `d35d5e9` fixed it and run 51952749110
  completed with all six jobs successful. Dependabot opened 13 update PRs
  (none merged); branch protection remains **Planned**.
- Documentation: `docs/ci-cd/README.md` (jobs/required checks, pinned
  versions/digests, supply-chain posture, Dependabot, branch protection and
  continuous deployment explicitly **Planned**, local reproduction, verified
  results); README, deployment guide, architecture overview, threat model
  v1.14 (T17/T18 updated; signing/digest pinning/branch protection **Planned**)
  and security architecture v1.13 updated.
- Tests: `backend/tests/unit/test_ci_config.py` guards least-privilege
  permissions, SHA-pinned Actions, required jobs/triggers, scanner digests,
  fail-closed scan flags, gitleaks allowlist scope, Dependabot coverage and
  documented **Planned** controls; Dockerfile invariants updated in
  `backend/tests/unit/test_deployment_config.py`.
- No database migration required.

### Phase 19 - Final integration & validation

- Re-ran the complete verification suite on commit `5436c56`: backend Ruff
  format/lint, mypy (94 files), lock check, Alembic upgrade/check, OpenAPI
  drift (30 paths), pip-audit, Bandit, full pytest (559 passed); frontend
  typecheck, ESLint, Vitest (12 tests), production build, npm audit (0
  vulnerabilities) and Playwright E2E (4 passed).
- Security/container checks: Gitleaks full history (20 commits, no leaks),
  Semgrep (0 findings, 126 targets / 261 rules), actionlint, Trivy
  HIGH/CRITICAL scans clean for both app images, CycloneDX SBOMs generated
  (backend 153 components, frontend 32); observed remote GitHub Actions run
  `51959969503` on `5436c56` completed with all six jobs successful.
- Production-style Compose validation (temporary fake env, torn down with
  `down -v`): migrations head `8b6f4c2a91d3`, one-shot `migrate`/`db-init`
  exit 0, readiness/SPA/API proxy/CSP checks, `oauth_not_configured` 503
  behavior without credentials, `/metrics` 404 via nginx and bearer-protected
  direct scrape with `Cache-Control: no-store`, runtime-role privilege probes
  (append-only audit/alembic, no schema CREATE), `pg_dump`/restore drill
  (21 tables), no fake secrets in container logs, image hardening inspection,
  and Chromium smoke of the built SPA login route.
- Documentation fixes: repaired an unclosed code fence and stale Trivy
  verification notes in `docs/security/SECURITY_ARCHITECTURE.md`; corrected the
  RUNBOOK CI note and T18 digest-pinning wording in the threat model; updated
  README status and added the consolidated Phase 19 verification report.
  Threat model v1.15 and security architecture v1.14 updated for Phase 19.
- Remaining external/planned gaps unchanged: live GitHub OAuth/App/webhook/S3,
  public host/TLS/WAF, branch protection, registry upload/signing/digest
  pinning/CD, stateful container hardening, secret manager, offsite backups
  and centralized observability.

### Phase 20 - Documentation & repository quality

- Added `CONTRIBUTING.md`, `SECURITY.md` and `.editorconfig` for contributor
  workflow, private vulnerability reporting and consistent editing defaults.
- Added `backend/tests/unit/test_repo_docs_quality.py` checking required repo
  documents, relative Markdown links and balanced code fences across project
  docs.
- Fixed broken ADR links in `docs/architecture/overview.md`, refreshed
  architecture non-decision/scaling notes to the current topology, updated
  README status/documentation index/license note, corrected frontend README
  E2E/CI wording, and refreshed `docs/security/SKILLS.md` for the installed
  workflows and Strix prerequisites.
- Documented that no open-source license has been selected yet (owner
  decision); no application code changed.

### Phase 21 - Git & GitHub management

- Completed final repository audit: `main` aligned with `origin/main`, clean
  working tree, only `.env.example`/`frontend/.env.example` tracked among
  env/secret-like filenames, conventional commit subjects, Gitleaks full
  history clean (22 commits, no leaks).
- Observed remote GitHub Actions runs `51960748787` (`ec09194`),
  `51961106659` (`1bc0c56`) and `51961594080` (`6370962`) completed with all six
  jobs successful; remote repository is public on `main` with 13 unmerged
  Dependabot PRs and no license file (owner decision documented).
- Updated final status/progress records and corrected the outstanding
  deployment-topology wording to list scanning/SBOM as implemented; no
  application code changed.
