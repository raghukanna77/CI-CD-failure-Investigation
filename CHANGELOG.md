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
- Unit and integration tests (228 passing with a real test database),
  including schema constraint, cascade, tenant-isolation, auth, RBAC,
  GitHub App, webhook signature/ingestion, HTTP client, crypto and OpenAPI
  secret-schema tests.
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
- **Open:** CSRF token for browser mutations, rate limiting, CI scanning and
  container images; tracked in `docs/security/THREAT_MODEL.md`.

### Known limitations

- No log retrieval/storage, investigation engine, workers or frontend yet.
- Webhook processing is synchronous and does not enqueue investigations until
  Celery/Redis arrive in Phase 11.
