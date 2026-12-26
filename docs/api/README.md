# API reference

REST API for **CI Failure Investigator**. The business API is mounted under
`/api/v1`; liveness and readiness probes live at the application root. The
machine-readable schema is committed at
[`openapi.json`](openapi.json) and served at `/openapi.json` when docs are
enabled (`/docs` Swagger UI, `/redoc` ReDoc). Docs endpoints are disabled in
production unless `DOCS_ENABLED=true`.

- **Base URL (local):** `http://localhost:8000` (the Vite dev server proxies
  `/api` and `/health` from `http://localhost:5173`)
- **Content type:** `application/json` for requests and responses; the webhook
  endpoint also validates `Content-Type: application/json`
- **Identifiers:** UUID strings for database resources; GitHub numeric IDs are
  exposed separately (for example `github_run_id`, `installation_id`)
- **Timestamps:** UTC ISO-8601 strings
- **Versioning:** breaking changes require a new API prefix; additive fields
  may be introduced within `/api/v1`

## Authentication, sessions and CSRF

There are no passwords and no bearer tokens for browser clients.

1. `GET /api/v1/auth/github/login` creates a single-use OAuth state row, sets a
   short-lived `HttpOnly` `cifi_oauth_state` cookie (`Path=/api/v1/auth`), and
   redirects to GitHub.
2. GitHub redirects to `GET /api/v1/auth/github/callback?code=...&state=...`.
   The callback validates the state against the cookie and database, exchanges
   the code server-side, revokes any prior session cookie, creates a
   server-side session, and sets the `cifi_session` cookie (`HttpOnly`,
   `SameSite=Lax`, `Secure` in production, `Path=/`). It then redirects to
   `FRONTEND_URL`. GitHub user tokens are stored encrypted server-side and
   cleared on logout; they never reach the browser.
3. Protected routes require the session cookie. Sessions expire
   (`SESSION_TTL_SECONDS`, default 8 h) and are revoked by
   `POST /api/v1/auth/logout`.
4. **CSRF:** every cookie-authenticated unsafe request (`POST`, `PUT`, `PATCH`,
   `DELETE`) must include `X-CSRF-Token`. Fetch it from
   `GET /api/v1/auth/csrf`, which returns `204` with the token in the
   `X-CSRF-Token` response header and `Cache-Control: no-store`. The token is
   an HMAC of the raw session cookie and `SECRET_KEY`, so it is bound to the
   exact session. Missing/mismatched tokens return `403 csrf_failed`. The
   frontend keeps it in memory only and retries once after refreshing on
   `csrf_failed`. `POST /api/v1/webhooks/github` is exempt because it uses
   HMAC-SHA256 over the raw body.

Example browser mutation:

```bash
# 1. Obtain the CSRF header (send the session cookie)
curl -i -b cookies.txt http://localhost:8000/api/v1/auth/csrf
# HTTP/1.1 204 No Content
# x-csrf-token: <token>
# cache-control: no-store

# 2. Echo it on the mutation
curl -b cookies.txt -X PATCH \
  -H 'Content-Type: application/json' \
  -H "X-CSRF-Token: $CSRF" \
  -d '{"monitoring_enabled": true}' \
  http://localhost:8000/api/v1/repositories/<repository_id>
```

## Roles and tenancy

Organisations are the tenant boundary. A user must be a member of an
organisation to see it; non-members receive `404` (not `403`) so resource
existence is not leaked across tenants. All repository-scoped routes resolve
the repository through the user's membership before doing anything else.

Role hierarchy: `viewer < developer < admin < owner`.

| Action | Minimum role |
|---|---|
| Read organisation, members, repositories, installations | `viewer` |
| Read workflow runs/jobs/log metadata, stored redacted log, parsed signals, investigation report/status | `viewer` |
| Toggle repository monitoring | `developer` |
| Sync workflow runs from GitHub, fetch job logs, run/queue/retry investigations | `developer` |
| Start GitHub App install, sync installation repositories | `admin` |
| Change roles among `viewer`/`developer`, remove viewers/developers | `admin` |
| Unlink a GitHub App installation | `owner` |
| Assign/remove `admin`/`owner` roles | `owner` (and the last owner cannot be demoted or removed -> `409`) |

UI role checks mirror these rules only to disable controls; the API enforces
them independently.

## Error envelope

Every error response, including validation failures, `413` body-limit
rejections and `403 csrf_failed`, uses:

```json
{
  "error": {
    "code": "conflict",
    "message": "An organization must keep at least one owner.",
    "details": []
  }
}
```

`details` is omitted when empty. Validation details contain only `location`,
`message` and `type` and never echo submitted input values (which may contain
secrets). `500` responses return a generic `internal_error`; stack traces and
internal details are never returned.

| HTTP | `code` | Meaning |
|---|---|---|
| 400 | `bad_request` | Malformed request or invalid state/header |
| 401 | `unauthenticated` | Missing, expired, revoked or invalid session |
| 401 | `invalid_signature` | Webhook HMAC verification failed |
| 403 | `forbidden` | Authenticated but role/permission is insufficient |
| 403 | `csrf_failed` | Cookie-authenticated unsafe request without a matching `X-CSRF-Token` |
| 404 | `not_found` | Resource does not exist or is outside the caller's tenant |
| 409 | `conflict` | State conflict (for example forcing a running investigation, last owner) |
| 410 | `log_expired` | Stored log passed its retention expiry; re-fetch it |
| 413 | `payload_too_large` | Request exceeds `MAX_REQUEST_BODY_BYTES` |
| 413 | `log_too_large` | Downloaded GitHub log exceeds `LOG_MAX_BYTES` |
| 415 | `unsupported_media_type` | Webhook body is not JSON |
| 422 | `validation_error` | Pydantic request validation failed (path/query/body) |
| 429 | `rate_limited` | Too many requests in the current window; honour `Retry-After` |
| 500 | `internal_error` | Unexpected server error (details logged server-side only) |
| 502 | `upstream_error` | GitHub or another upstream returned an invalid response |
| 503 | `upstream_rate_limited` | Upstream rate limit reached; retry later |
| 503 | `service_unavailable` | Generic dependency unavailable |
| 503 | `database_unavailable` | Readiness probe could not reach PostgreSQL |
| 503 | `oauth_not_configured` | GitHub OAuth client settings are missing |
| 503 | `github_app_not_configured` | GitHub App settings/private key are missing |
| 503 | `webhook_not_configured` | `GITHUB_WEBHOOK_SECRET` is unset (fail closed) |
| 503 | `orchestration_not_configured` | Queue endpoint called while `ORCHESTRATION_BACKEND=inline` |
| 503 | `log_storage_unavailable` | Stored log backend could not be read |

Common limits and defaults: `MAX_REQUEST_BODY_BYTES=1000000` (1 MB request
body cap, enforced for chunked bodies too), `WEBHOOK_MAX_BODY_BYTES=1000000`,
`LOG_MAX_BYTES=20000000`, `LOG_RESPONSE_MAX_BYTES=1000000`,
`LOG_MAX_LINES=200000`, run list `limit` 1-100 (default 20), `conclusion`
filter max 32 chars.

### Rate limiting

`RateLimitMiddleware` applies fixed-window limits per client and bucket and
returns `429 rate_limited` with `Retry-After`, `X-RateLimit-Limit` and
`X-RateLimit-Remaining: 0` (security headers, request id and CORS headers are
still present). Defaults per 60 s (`RATE_LIMIT_WINDOW_SECONDS`):

| Bucket | Scope | Env var | Default |
|---|---|---|---|
| `auth` | All `/api/v1/auth/*` endpoints | `RATE_LIMIT_AUTH_REQUESTS` | 30 |
| `mutation` | `POST`/`PUT`/`PATCH`/`DELETE` under `/api/v1` (excluding webhook) | `RATE_LIMIT_MUTATION_REQUESTS` | 120 |
| `read` | `GET`/`HEAD`/`OPTIONS` under `/api/v1` | `RATE_LIMIT_READ_REQUESTS` | 600 |
| `webhook` | `POST /api/v1/webhooks/github` | `RATE_LIMIT_WEBHOOK_REQUESTS` | 120 |

All buckets are keyed by the resolved client IP (session-cookie-derived keys
would let a client mint unlimited buckets by rotating arbitrary cookie values;
clients behind the same NAT therefore share a limit). Identities are
HMAC/SHA-256 digests with `RATE_LIMIT_KEY_PREFIX`; raw IPs are never used as
limiter keys. `X-Forwarded-For` is ignored unless
`RATE_LIMIT_TRUSTED_PROXY_HOPS` is set to the exact number of trusted proxies
in front of the API. Redis (`REDIS_URL`) backs shared counters in production;
local/test runs use a bounded in-process limiter, and a backend error logs a
warning and falls back in-process. Set `RATE_LIMIT_ENABLED=false` only in
local development (`ENVIRONMENT=production` rejects it). Limits are per
client/worker, not a substitute for an edge DDoS/WAF control.

## Endpoints

### Health and observability

| Method | Path | Auth | Success | Notes |
|---|---|---|---|---|
| `GET` | `/health` | none | `200 HealthResponse` | Liveness; never touches the database. `{status, service, version, environment}` |
| `GET` | `/health/ready` | none | `200 ReadinessResponse` or `503 database_unavailable` | Readiness; probes PostgreSQL. `{status, checks: {database: "ok"}}` |
| `GET` | `/metrics` | none or bearer token | `200` Prometheus text | Per-process operational metrics. Disabled (`404 not_found`) when `METRICS_ENABLED=false`; production defaults to disabled and requires `METRICS_BEARER_TOKEN` (`Authorization: Bearer <token>`) when enabled. Responses use `Cache-Control: no-store`. |

Metrics use bounded labels only: HTTP method, matched route template (or
`unmatched`), status code, rate-limit bucket, webhook event/outcome,
readiness check/result, investigation mode/outcome and purge counts. Tenant
ids, user ids, IP addresses, raw paths, query strings, tokens, request bodies
and log contents are never metric labels. Health probes and `/metrics` scrapes
are excluded from HTTP request metrics and access logs. Every response carries
`X-Request-ID`; structured logs redact recognised secret shapes and bound
field lengths. Celery workers receive the originating `request_id` in task
headers and emit correlated task outcome logs.

### Auth

| Method | Path | Auth | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/auth/github/login` | none | `302` redirect | Starts OAuth; sets `cifi_oauth_state` cookie. `503 oauth_not_configured` if unset |
| `GET` | `/api/v1/auth/github/callback` | OAuth state cookie | `302` to `FRONTEND_URL` | Query `code`, `state`, optional `error`. Sets `cifi_session` cookie; revokes prior session; deletes state cookie |
| `POST` | `/api/v1/auth/logout` | session + CSRF | `204` | Revokes the current session and clears the cookie. Idempotent |
| `GET` | `/api/v1/auth/csrf` | session | `204` | No body; token in `X-CSRF-Token` response header, `Cache-Control: no-store` |
| `GET` | `/api/v1/auth/me` | session | `200 MeResponse` | Current user and organization memberships |

`MeResponse`:

```json
{
  "user": {
    "id": "uuid",
    "login": "alice",
    "name": "Alice Example",
    "email": "alice@example.com",
    "avatar_url": "https://avatars.githubusercontent.com/u/1"
  },
  "memberships": [
    {
      "organization_id": "uuid",
      "organization_name": "Acme",
      "organization_slug": "acme",
      "role": "developer"
    }
  ]
}
```

### Organisations and members

| Method | Path | Role | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/organizations` | authenticated | `200 list[OrganizationSummary]` | `{id, name, slug, role}` for each membership |
| `GET` | `/api/v1/organizations/{organization_id}` | viewer | `200 OrganizationDetail` | `{id, name, slug, github_account_id, created_at}` |
| `GET` | `/api/v1/organizations/{organization_id}/repositories` | viewer | `200 list[RepositoryOut]` | Repositories linked via GitHub App installations |
| `GET` | `/api/v1/organizations/{organization_id}/members` | viewer | `200 list[MemberOut]` | `{user_id, login, name, role}` |
| `PATCH` | `/api/v1/organizations/{organization_id}/members/{user_id}` | admin | `200 MemberOut` | Body `{"role": "viewer"\|"developer"\|"admin"\|"owner"}` (`extra="forbid"`). Admin cannot manage admins/owners or grant admin/owner; last owner protected (`409`) |
| `DELETE` | `/api/v1/organizations/{organization_id}/members/{user_id}` | admin | `204` | Same role and last-owner rules; `404` if not a member |
| `GET` | `/api/v1/organizations/{organization_id}/audit-logs` | admin | `200 list[AuditLogOut]` | Newest-first append-only audit events for the organisation; query `limit` 1-100 (default 50) |

`AuditLogOut`: `id`, `action`, `resource_type`, `resource_id`,
`actor_user_id`, `actor_login`, `ip_address`, `user_agent`, `context`,
`created_at`. Recorded actions include `auth.login`, `auth.logout`
(organisation-less, so not shown by this endpoint), membership role/removal,
repository monitoring, GitHub installation lifecycle, workflow sync/log
fetches and reads, and investigation queue/complete/fail/requeue transitions.
`context` contains only bounded identifiers/enums/booleans, never raw logs,
session cookies, OAuth tokens or secrets.

### Repositories

| Method | Path | Role | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/repositories/{repository_id}` | viewer | `200 RepositoryOut` | Tenant-scoped; cross-tenant returns `404` |
| `PATCH` | `/api/v1/repositories/{repository_id}` | developer | `200 RepositoryOut` | Body `{"monitoring_enabled": true}` only (`extra="forbid"`); controls webhook auto-enqueue |

`RepositoryOut` fields: `id`, `github_repository_id`, `owner_login`, `name`,
`full_name`, `default_branch`, `language`, `private`, `archived`,
`monitoring_enabled`, `created_at`, `updated_at`. Installation IDs, storage
keys and tokens are never returned.

### GitHub App

| Method | Path | Role | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/organizations/{organization_id}/github/installations` | viewer | `200 list[GithubInstallationOut]` | `{id, installation_id, account_login, account_type, suspended_at, created_at, repositories}` |
| `POST` | `/api/v1/organizations/{organization_id}/github/installations/start` | admin | `200 InstallationStartOut` | `{install_url}`; sets `cifi_install_state` cookie (`Path=/api/v1/github`); `503 github_app_not_configured` |
| `GET` | `/api/v1/github/install/callback` | session + state cookie | `302` to `{FRONTEND_URL}/organizations/{org_id}/github` | Query `installation_id`, `setup_action`, `state`. State is single-use and bound to user+org; server verifies via GitHub that the user can access the installation before linking/syncing |
| `POST` | `/api/v1/organizations/{organization_id}/github/installations/{installation_id}/sync` | admin | `200 GithubInstallationOut` | Re-syncs selected repositories from GitHub; deselected repositories are removed locally (cascading runs); suspended installations handled |
| `DELETE` | `/api/v1/organizations/{organization_id}/github/installations/{installation_id}` | owner | `204` | Unlinks the installation and deletes its local repositories/runs |

`account_type` is `"user"` or `"organization"`. Installation access tokens are
cached in server process memory only and never appear in a schema or response.

### Workflow runs, jobs and logs

| Method | Path | Role | Success | Notes |
|---|---|---|---|---|
| `GET` | `/api/v1/repositories/{repository_id}/runs` | viewer | `200 list[WorkflowRunOut]` | Query `limit` 1-100 (default 20), `conclusion` (max 32). Ordered newest first |
| `POST` | `/api/v1/repositories/{repository_id}/runs/sync` | developer | `200 RunSyncOut` | Pulls recent runs/jobs from GitHub (`runs_synced`, `jobs_synced`); `503 github_app_not_configured` / `502`/`503` upstream errors |
| `GET` | `/api/v1/repositories/{repository_id}/runs/{run_id}` | viewer | `200 WorkflowRunDetailOut` | Run plus `jobs` (with ordered `steps` and optional `log` metadata) |
| `POST` | `/api/v1/repositories/{repository_id}/runs/{run_id}/logs` | developer | `200 LogFetchOut` | Query `force=false`. Fetches and redacts failed-job logs for the run; returns `{stored, skipped, failed}` |
| `POST` | `/api/v1/repositories/{repository_id}/jobs/{job_id}/log` | developer | `200 WorkflowLogMetadataOut` | Query `force=false`. Fetches/redacts a single job log; `413 log_too_large` if over `LOG_MAX_BYTES`; stores metadata only in PostgreSQL |
| `GET` | `/api/v1/repositories/{repository_id}/jobs/{job_id}/log` | viewer | `200 WorkflowLogContentOut` | Stored redacted plain text (`content`, `content_truncated`) plus metadata. `404` if no log, `410 log_expired`, `503 log_storage_unavailable` |
| `GET` | `/api/v1/repositories/{repository_id}/jobs/{job_id}/log/analysis` | viewer | `200 ParsedLogOut` | Deterministic parsing of the stored redacted log into sections, counts, exit codes and line-anchored signals; `404`/`410`/`503` as above |

`WorkflowRunOut`: `id`, `github_run_id`, `workflow_id`, `workflow_name`,
`head_branch`, `head_sha`, `event`, `status`, `conclusion`, `run_attempt`,
`run_started_at`, `started_at`, `completed_at`, `duration_seconds`,
`html_url`, `actor_login`, `created_at`, `updated_at`.

`WorkflowLogMetadataOut`: `size_bytes`, `sha256`, `redaction_version`,
`content_type`, `is_truncated`, `fetched_at`, `expires_at`.
`WorkflowLogContentOut` adds `content` and `content_truncated`.

`ParsedLogOut`:

```json
{
  "line_count": 1200,
  "truncated": false,
  "signals_truncated": false,
  "sections": ["Install dependencies", "Run tests"],
  "signals": [
    {
      "kind": "python_module_error",
      "line_number": 842,
      "excerpt": "ModuleNotFoundError: No module named 'requests'",
      "section": "Run tests",
      "exit_code": 1,
      "timestamp": null
    }
  ],
  "error_count": 1,
  "warning_count": 0,
  "exit_codes": [1],
  "first_signal_line": 842
}
```

Logs are untrusted input: ANSI/control/bidi characters are stripped, secret
patterns are redacted before storage, response content is capped, and
`##[add-mask]` payloads are never parsed/echoed. Markup is returned as literal
text; clients must render it as text (never HTML).

### Investigations

| Method | Path | Role | Success | Notes |
|---|---|---|---|---|
| `POST` | `/api/v1/repositories/{repository_id}/runs/{run_id}/investigation` | developer | `200 InvestigationReportOut` | Synchronous deterministic classification + historical comparison + evidence/hypotheses. Query `force=false`; `force=true` re-runs and replaces derived rows. Intended for manual/inline use; production auto-enqueue uses Celery |
| `GET` | `/api/v1/repositories/{repository_id}/runs/{run_id}/investigation` | viewer | `200 InvestigationReportOut` | Latest persisted report; `404` if none exists |
| `POST` | `/api/v1/repositories/{repository_id}/runs/{run_id}/investigation/queue` | developer | `202 InvestigationJobOut` | Query `force=false`. Requires `ORCHESTRATION_BACKEND=celery`; inline mode returns `503 orchestration_not_configured`. Duplicate calls while queued/running are idempotent; `force=true` while `running` returns `409`; a completed job is only re-queued with `force=true`; failed/cancelled jobs are re-queued by default |
| `GET` | `/api/v1/repositories/{repository_id}/runs/{run_id}/investigation/status` | viewer | `200 InvestigationJobOut` | Latest job state; `404` if no job exists for the run |

`InvestigationJobOut` fields: `id`, `workflow_run_id`, `status`
(`pending` \| `queued` \| `running` \| `completed` \| `failed` \| `cancelled`),
`attempt`, `max_attempts`, `failure_count`, `queued_at`, `started_at`,
`completed_at`, `error_code`, `error_message`. Internal task IDs are never
returned. Error codes/messages are generic (`queue_unavailable`,
`investigation_failed`, `stale_timeout`, ...); broker/exception details are
never exposed.

Job lifecycle: queue endpoint/webhook writes a durable `queued` row and
commits before publishing the Celery task. Publish failure leaves the row
`queued` with `queue_unavailable`; stale-recovery or retry re-publishes it.
Workers lock the row, ignore tasks for missing/final-state jobs, increment
`failure_count` on errors and retry with bounded backoff until
`INVESTIGATION_MAX_ATTEMPTS`, then mark `failed`. Broker redelivery of a
completed job never re-runs it; only an explicit manual forced request may
replace a report.

`InvestigationReportOut`:

```json
{
  "id": "uuid",
  "investigation_job_id": "uuid",
  "workflow_run_id": "uuid",
  "summary": "Dependency installation failure caused by a missing Python module.",
  "primary_category": "dependency_installation",
  "overall_confidence": 0.82,
  "engine_version": "1",
  "generated_at": "2026-01-03T10:06:00Z",
  "classifications": [
    {
      "id": "uuid",
      "category": "dependency_installation",
      "confidence": 0.82,
      "rule_id": "python-module-not-found",
      "explanation": "...",
      "is_primary": true
    }
  ],
  "comparisons": [
    {
      "id": "uuid",
      "baseline_workflow_run_id": "uuid-or-null",
      "comparison_type": "previous_success",
      "summary": "...",
      "details": {"baseline_conclusion": "success"},
      "limitations": "...",
      "created_at": "2026-01-03T10:06:00Z"
    }
  ],
  "evidence": [
    {
      "id": "uuid",
      "source_type": "log",
      "evidence_type": "error_message",
      "workflow_job_id": "uuid-or-null",
      "workflow_step_id": "uuid-or-null",
      "line_start": 7,
      "line_end": 7,
      "message": "bounded, redacted excerpt (<=500 chars)",
      "relevance": 0.95,
      "created_at": "2026-01-03T10:06:00Z"
    }
  ],
  "hypotheses": [
    {
      "id": "uuid",
      "rank": 1,
      "category": "dependency_installation",
      "description": "...",
      "confidence": 0.82,
      "uncertainty_note": "...",
      "recommended_next_step": "...",
      "created_at": "2026-01-03T10:06:00Z",
      "evidence": [{"evidence_id": "uuid", "relationship": "supports"}]
    }
  ]
}
```

Enums:

- `FailureCategory`: `dependency_installation`, `compilation`, `unit_test`,
  `integration_test`, `linting`, `build_configuration`,
  `environment_configuration`, `network`, `authentication`,
  `resource_exhaustion`, `timeout`, `unknown`
- `ComparisonType`: `previous_success`, `previous_failure`,
  `same_branch_success`
- `EvidenceSource`: `log`, `metadata`, `comparison`, `workflow_definition`
- `EvidenceType`: `error_message`, `stack_trace`, `failed_step`,
  `changed_file`, `dependency_change`, `configuration_change`,
  `duration_anomaly`, `other`
- `HypothesisRelationship`: `supports`, `contradicts`

The engine is deterministic: no LLM is required, confidence is bounded, and
`unknown` is reported honestly when evidence is missing or a run was cancelled.
Report responses never include raw log bodies, storage keys or secrets.

### Webhooks

#### `POST /api/v1/webhooks/github`

Authenticated by GitHub's `X-Hub-Signature-256: sha256=<hex>` header: an
HMAC-SHA256 of the exact raw request body using `GITHUB_WEBHOOK_SECRET`,
compared in constant time. The endpoint fails closed with
`503 webhook_not_configured` when the secret is unset.

Required headers: `X-Hub-Signature-256`, `X-GitHub-Delivery` (1-64 chars of
`[A-Za-z0-9._-]`), `X-GitHub-Event` (lowercase event name), and
`Content-Type: application/json*`. Body size is capped by
`WEBHOOK_MAX_BODY_BYTES` (1 MB); non-finite JSON constants (`NaN`, `Infinity`)
are rejected.

Responses:

| HTTP | Body | Meaning |
|---|---|---|
| `202` | `{"status":"processed"}` | Delivery recorded and applied; queued investigation tasks published after commit (Celery mode) |
| `202` | `{"status":"ignored"}` | Delivery recorded; event type not handled |
| `202` | `{"status":"failed"}` | Delivery recorded; handler failed safely (safe to let GitHub retry with same delivery ID) |
| `200` | `{"status":"duplicate"}` | `X-GitHub-Delivery` already recorded; idempotent no-op |
| `400` | error envelope | Missing/invalid delivery or event header, or invalid JSON object |
| `401` | `invalid_signature` | Signature missing/mismatched |
| `413` | `payload_too_large` | Body cap exceeded |
| `415` | `unsupported_media_type` | Not JSON content type |
| `503` | `webhook_not_configured` | Secret unset |

Handled events: `ping` (no-op), `installation` (created/deleted/suspend/
unsuspend), `installation_repositories` (added/removed repositories),
`workflow_run` (metadata sync; auto-enqueue for completed failed runs when
Celery is enabled, repository monitoring is on and the installation is not
suspended), and `workflow_job` (job/step sync and log metadata when
available). Unknown events are recorded as ignored. The endpoint never logs
or echoes payloads, signatures or secrets.

### Machine-readable schema

- Snapshot: [`docs/api/openapi.json`](openapi.json) (OpenAPI 3.1)
- Regenerate from `backend/`:

```bash
uv run python scripts/export_openapi.py ../docs/api/openapi.json
```

A unit test fails if the committed snapshot drifts from the application
schema, and verifies every OpenAPI path is documented in this file.

## End-to-end examples

```bash
BASE=http://localhost:8000

# Health and metrics
curl "$BASE/health"
curl "$BASE/health/ready"
curl -H "Authorization: Bearer $METRICS_TOKEN" "$BASE/metrics"

# Browser auth (after completing GitHub OAuth in a browser and saving cookies)
curl -b cookies.txt "$BASE/api/v1/auth/me"
curl -i -b cookies.txt "$BASE/api/v1/auth/csrf"       # read X-CSRF-Token
CSRF=$(curl -s -D - -o /dev/null -b cookies.txt "$BASE/api/v1/auth/csrf" \
  | awk 'tolower($1)=="x-csrf-token:" {print $2}' | tr -d '\r')

# List runs and inspect one
curl -b cookies.txt "$BASE/api/v1/repositories/$REPO_ID/runs?limit=20&conclusion=failure"
curl -b cookies.txt "$BASE/api/v1/repositories/$REPO_ID/runs/$RUN_ID"

# Fetch logs (developer) and analyze a job log (viewer)
curl -b cookies.txt -X POST -H "X-CSRF-Token: $CSRF" \
  "$BASE/api/v1/repositories/$REPO_ID/runs/$RUN_ID/logs"
curl -b cookies.txt "$BASE/api/v1/repositories/$REPO_ID/jobs/$JOB_ID/log/analysis"

# Queue an investigation and poll its durable status
curl -b cookies.txt -X POST -H "X-CSRF-Token: $CSRF" \
  "$BASE/api/v1/repositories/$REPO_ID/runs/$RUN_ID/investigation/queue"
curl -b cookies.txt \
  "$BASE/api/v1/repositories/$REPO_ID/runs/$RUN_ID/investigation/status"
curl -b cookies.txt \
  "$BASE/api/v1/repositories/$REPO_ID/runs/$RUN_ID/investigation"

# Inline synchronous investigation (localhost/development only)
curl -b cookies.txt -X POST -H "X-CSRF-Token: $CSRF" \
  "$BASE/api/v1/repositories/$REPO_ID/runs/$RUN_ID/investigation?force=true"
```

## Documentation verification

```bash
cd backend
uv run pytest tests/unit/test_openapi_safety.py tests/unit/test_openapi_docs.py
```

`test_openapi_safety.py` keeps secret-shaped fields out of schemas and query
parameters. `test_openapi_docs.py` checks the committed OpenAPI snapshot,
operation summaries/tags/unique operation IDs, redirect status documentation,
and that every OpenAPI path appears in this reference.
