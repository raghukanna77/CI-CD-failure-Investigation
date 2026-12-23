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
- **Open:** CSRF token for browser mutations, rate limiting, CI scanning and
  container images; tracked in `docs/security/THREAT_MODEL.md`.

### Known limitations

- No background workers or frontend yet.
- Parsed log signals are computed on demand; bounded redacted evidence
  excerpts are persisted in `evidence_items` and share the report/run
  lifecycle.
- Historical comparison, classification and evidence/hypothesis generation run
  synchronously on the request until Celery workers arrive in Phase 11;
  baseline comparison is bounded to metadata and signal-kind deltas (no
  semantic log similarity).
- Webhook processing is synchronous and does not enqueue investigations until
  Celery/Redis arrive in Phase 11.
- S3 storage is verified with a fake client only; live object-storage testing
  and deployment wiring arrive in Phase 17. Expired-log purge is a service
  function until worker scheduling exists.
