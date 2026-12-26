# Security architecture

- **Version:** 1.9
- **Date:** 2026-12-26
- **Scope:** controls implemented through Phase 14 (backend workflow/log
  retrieval, redaction, storage, deterministic parsing, classification,
  historical comparison, evidence/hypotheses, Celery/Redis orchestration, plus
  the React frontend, CSRF protection and Playwright browser E2E on an isolated
  seeded stack). Planned controls are labelled **Planned**.
- **Companion documents:** `THREAT_MODEL.md`, `SKILLS.md`.

## 1. Authentication model

**Decision: GitHub OAuth App + server-side opaque sessions. No passwords.**

Why:

- The product already requires a GitHub identity; storing passwords would add
  hashing, reset, breach and MFA burden with no benefit.
- Server-side sessions are rows in `user_sessions`, so logout, expiry and
  administrative revocation take effect immediately. A JWT cannot be revoked
  without a denylist, which reintroduces server state anyway.

### Login flow (implemented)

```
Browser ──GET /api/v1/auth/github/login──> API
  API: create random state -> store SHA-256(state) in oauth_states (10 min TTL)
       set HttpOnly cookie cifi_oauth_state (path=/api/v1/auth, SameSite=Lax)
       302 -> https://github.com/login/oauth/authorize?...&state=...
Browser ──GET /api/v1/auth/github/callback?code&state──> API
  API: compare query state with cookie state (constant time)
       atomically consume state row (UPDATE ... WHERE consumed_at IS NULL)
       exchange code for access token (server-side only)
       fetch profile, upsert user, create personal org on first login
       revoke previous session cookie if present (session fixation defence)
       insert session row with SHA-256(token), set cifi_session cookie
       302 -> FRONTEND_URL
```

Properties:

| Property | Implementation |
|---|---|
| CSRF on login | Random `state`, bound to browser cookie, single-use row, 10 min expiry |
| Code replay | `state` consumed atomically; GitHub codes are single-use |
| Session token storage | Browser: `HttpOnly`, `SameSite=Lax`, `Secure` (production / explicit), `Path=/`; DB: SHA-256 hash only |
| Session fixation | Existing session revoked on new login; new token issued |
| Session expiry | `expires_at` (default 8 h, configurable `SESSION_TTL_SECONDS`) |
| Revocation | `POST /api/v1/auth/logout` sets `revoked_at` and clears cookie; lookup rejects revoked/expired rows |
| GitHub token handling | Access token used for profile and installation-ownership checks; stored encrypted at rest in the session row (Fernet, key derived from `SECRET_KEY`) and cleared on logout; never logged |
| Unconfigured OAuth | Endpoints return `503 oauth_not_configured`; no insecure fallback |
| Error handling | GitHub failures map to `502 upstream_error` without echoing upstream bodies or tokens |

**Not implemented / accepted for now:** PKCE is not used (GitHub's OAuth web
flow does not require it for confidential clients; the client secret stays
server-side). Per-session CSRF headers for state-changing API requests are
implemented (see section 2.9). Rate limiting on login/callback and other
endpoints is **Planned** (Phase 15).

## 2. Authorization model (implemented)

Tenant boundary = `organizations`. Users join via `organization_members` with
one of four roles. Role checks live in `app/security/permissions.py`; routes
depend on `require_organization_role(minimum)` or
`require_repository_role(minimum)` in `app/api/deps.py`.

### Role matrix

| Action | Viewer | Developer | Admin | Owner |
|---|---|---|---|---|
| View org, members, repositories, runs, jobs, stored logs, parsed analysis and investigations | yes | yes | yes | yes |
| Toggle repository `monitoring_enabled` | no | yes | yes | yes |
| Trigger GitHub run sync / fetch job logs / classify runs | no | yes | yes | yes |
| Change member role to viewer/developer | no | no | yes | yes |
| Change member role to admin/owner | no | no | no | yes |
| Modify/remove an admin or owner | no | no | no | yes |
| Remove viewer/developer | no | no | yes | yes |
| Demote/remove the last owner | no | no | no | no (`409`) |

### Tenant isolation rules

1. Every read/write helper in `app/repositories/` takes the acting `user_id`
   and joins through `organization_members`. There is no unfiltered
   `get_repository(id)`.
2. `require_organization_role` returns `404` when the user has no membership,
   and `403` only when the user is a member with an insufficient role. This
   avoids leaking the existence of other tenants' objects.
3. Repository access resolves the repository and its owning installation in one
   scoped query; the role is then checked against the owning organisation.
4. Request schemas use `extra="forbid"` and contain only mutable fields, so
   `installation_id`, `github_repository_id`, `organization_id` or ownership
   fields cannot be mass-assigned.

Tests: `backend/tests/integration/test_authorization.py` (anonymous access,
cross-tenant 404s for org/member/repo endpoints, every role boundary, last-owner
protection, mass-assignment rejection) and `test_auth.py` (login, state
validation/replay/expiry, session expiry, revocation, forged cookie, fixation).

## 2.1 GitHub App integration (implemented — Phase 4)

GitHub App credentials are configured with `GITHUB_APP_ID`,
`GITHUB_APP_SLUG` and either `GITHUB_APP_PRIVATE_KEY` or
`GITHUB_APP_PRIVATE_KEY_PATH` (mounted secret). When unset, installation
endpoints return `503 github_app_not_configured`.

### Tokens and keys

| Item | Handling |
|---|---|
| App private key | `SecretStr` or mounted file, read on demand; never logged, serialised or returned; `GITHUB_API_BASE_URL` must be HTTPS (loopback allowed for tests) |
| App JWT | RS256, `iss = app id`, 9-minute lifetime (`APP_JWT_TTL_SECONDS = 540`), generated per request, never stored |
| Installation access token | Minted via `POST /app/installations/{id}/access_tokens`; cached in process memory only, refreshed 5 min before expiry (`GITHUB_TOKEN_REFRESH_MARGIN_SECONDS`); never in API responses or logs |
| User OAuth token | Needed to verify the user can see an installation; encrypted with Fernet (key derived from `SECRET_KEY` via SHA-256) in `user_sessions.github_access_token_encrypted`; cleared when the session is revoked |

### Installation flow

```
POST /api/v1/organizations/{org}/github/installations/start   (role >= admin)
  API: state = random; store SHA-256(state) with user_id + organization_id (10 min TTL)
       set HttpOnly/SameSite=Lax cookie cifi_install_state (path=/api/v1/github)
       return {"install_url": "https://github.com/apps/{slug}/installations/new?state=..."}
Browser -> GitHub installs/updates the App -> redirect:
GET /api/v1/github/install/callback?installation_id=&setup_action=&state=
  API: requires session; compare state with cookie (constant time)
       atomically consume state row; check row.user_id == session user
       call GitHub GET /user/installations with the user's OAuth token
       -> 403 if installation not visible to this user
       -> 409 if installation is linked to another organization
       fetch installation + repositories, upsert installation and repository metadata
       delete state cookie; 302 -> FRONTEND_URL/organizations/{org}/github
```

Ownership verification is essential because installation IDs are sequential
integers: without the `GET /user/installations` check, any signed-in user could
claim another organisation's installation. The state row is bound to both the
user and the target organisation, so a state created for one organisation cannot
be replayed against another.

### Endpoints and RBAC

| Endpoint | Minimum role |
|---|---|
| `POST /organizations/{org}/github/installations/start` | Admin |
| `GET /organizations/{org}/github/installations` | Viewer |
| `POST /organizations/{org}/github/installations/{installation_id}/sync` | Admin |
| `DELETE /organizations/{org}/github/installations/{installation_id}` | Owner |
| `GET /github/install/callback` | Authenticated session |

All organisation-scoped routes use `require_organization_role`; non-members get
`404`. `sync` re-verifies GitHub access with the acting user's token.

### Sync and error handling

- Repository listing is paginated (100 per page, max 50 pages). If the cap is
  reached the client raises rather than returning a partial list, because a
  partial list would cause the sync to delete repositories beyond the cap.
- Repositories present locally but no longer selected in the installation are
  deleted (their workflow runs cascade).
- `monitoring_enabled` is a local setting and is preserved across syncs; new
  repositories start disabled.
- Transient failures (network, 5xx) retry up to `GITHUB_MAX_RETRIES` (default
  3) with exponential backoff 0.5s-8s. Rate limits with a wait over 10s fail
  fast with `503 upstream_rate_limited` instead of blocking a request/worker.
- Non-JSON or malformed payloads map to `502 upstream_error`; `404` from GitHub
  maps to `404`.

### Tests

- `tests/integration/test_github_app.py`: start flow RBAC/state binding,
  callback ownership checks, single-use/expired/missing state, duplicate
  linking `409`, suspended installation, list/sync/unlink permissions and
  cross-tenant `404`s, no token leakage in responses.
- `tests/unit/test_github_app_client.py`: JWT signing, token cache/refresh,
  pagination, bounded retries, rate-limit behaviour, error mapping.
- `tests/unit/test_openapi_safety.py`: no secret-shaped fields in the OpenAPI
  schema.
- `tests/unit/test_crypto.py`: encryption round-trip, wrong key and tamper
  detection.

## 2.2 GitHub webhook ingestion (implemented — Phase 5)

`POST /api/v1/webhooks/github` receives GitHub App webhook deliveries. The
endpoint is unauthenticated by session; GitHub authenticates each request with
an HMAC-SHA256 signature.

### Request pipeline

1. **Fail closed:** if `GITHUB_WEBHOOK_SECRET` is unset or empty, return
   `503 webhook_not_configured`. Unsigned payloads are never accepted.
2. **Body limit:** reject `Content-Length` or actual raw body above
   `WEBHOOK_MAX_BODY_BYTES` (default 1,000,000) with `413 payload_too_large`.
   The global request-body middleware also applies.
3. **Signature:** compute HMAC-SHA256 over the exact raw bytes and compare
   `X-Hub-Signature-256` in constant time (`hmac.compare_digest`) with a header
   length cap. Missing/malformed/wrong signatures return `401
   invalid_signature` without detail.
4. **Metadata:** require `Content-Type: application/json` (`415`), a valid
   `X-GitHub-Delivery` and `X-GitHub-Event` (`400`), and a JSON object body
   (`400`). Non-finite JSON numbers (`NaN`/`Infinity`) and excessive nesting
   are rejected.
5. **Idempotency and handling:** insert the `webhook_deliveries` row keyed by
   unique `delivery_id`; a duplicate returns `200 {"status": "duplicate"}`
   without re-applying the payload. Handling and the delivery row share one
   transaction. Invalid payloads are recorded `failed` and acknowledged with
   `202`; unexpected errors roll back (including the delivery row) so GitHub's
   retry can process the delivery again.
6. **Response:** `202 {"status": "processed" | "ignored" | "failed"}`.

No signature, secret or raw payload is logged. Payload validation errors report
only field locations, never values.

### Events handled

| Event | Action | Effect |
|---|---|---|
| `ping` | any | Acknowledged and recorded |
| `installation` | `created`, `suspend`, `unsuspend`, `deleted` | Update account metadata/suspension, or delete the local installation (cascades repositories and runs) for known installations |
| `installation_repositories` | `added`, `removed` | Upsert or delete repositories for a known installation; `monitoring_enabled` is preserved |
| `workflow_run` | any | Upsert run metadata by `(repository, github_run_id, run_attempt)`, including status, conclusion, timestamps and duration |
| `workflow_job` | any | Upsert job and steps; creates a placeholder run if `workflow_run` has not arrived yet |
| anything else | any | Recorded as `ignored` |

Repository lookups require the payload's repository to belong to the payload's
installation, so a signed payload cannot map a repository into another tenant's
installation. Events for unknown installations or repositories are ignored.
Investigation enqueueing is **Planned** for Phase 11 (Celery/Redis); today the
endpoint stores run/job metadata synchronously.

### Tests

- `tests/unit/test_webhook_signature.py`: valid/tampered/wrong-secret/missing/
  malformed/oversized/non-ASCII signature headers, empty secret.
- `tests/integration/test_webhooks.py`: fail-closed unconfigured secret,
  signature and body tampering, content-type/header/JSON validation, body cap,
  duplicate delivery idempotency, no secret/signature logging, installation
  suspend/unsuspend/created/deleted, repository add/update/remove preserving
  `monitoring_enabled`, run/job/step ingestion and updates, attempt separation,
  cross-installation mismatch rejection, malformed payload recording.

## 2.3 Workflow and log retrieval, storage and redaction (implemented — Phase 6)

### Settings

| Variable | Default | Purpose |
|---|---|---|
| `LOG_STORAGE_BACKEND` | `local` | `local` filesystem (development) or `s3` (S3-compatible; requires the optional `s3` extra with `boto3`) |
| `LOG_STORAGE_LOCAL_ROOT` | `var/logs` | Local storage root; resolved once and enforced on every key |
| `LOG_MAX_BYTES` | `20_000_000` | Maximum downloaded log size; larger artifacts are rejected (`413 log_too_large`) |
| `LOG_MAX_LINES` | `200_000` | Maximum retained lines; excess lines are dropped and `is_truncated=true` |
| `LOG_RESPONSE_MAX_BYTES` | `1_000_000` | Maximum bytes returned by the log read endpoint (`content_truncated=true` when cut) |
| `LOG_RETENTION_DAYS` | `30` | `expires_at` written on each artifact; expired reads return `410 log_expired` |
| `LOG_FETCH_MAX_JOBS_PER_RUN` | `10` | Bound on jobs fetched per run sync/log batch |
| `LOG_SYNC_MAX_RUNS` | `20` | Bound on runs pulled per sync |
| `LOG_S3_*` | unset | Bucket (required for `s3`), prefix, region, endpoint, credentials (`SecretStr`), TLS and server-side encryption (default on). Endpoint URLs must be HTTPS or loopback |

### Retrieval and storage pipeline

1. **Metadata sync** (`POST /repositories/{id}/runs/sync`, role >= developer):
   pulls the newest `LOG_SYNC_MAX_RUNS` runs and up to
   `LOG_FETCH_MAX_JOBS_PER_RUN` jobs per run via the GitHub App installation
   token, then upserts runs/jobs/steps using the same helpers as webhooks
   (`app/services/workflow_ingestion.py`). Jobs whose `run_id`/`run_attempt` do
   not match the run are ignored. Suspended installations return `409`.
2. **Log fetch** (`POST /repositories/{id}/jobs/{job_id}/log` or
   `POST /repositories/{id}/runs/{run_id}/logs`, role >= developer): only
   completed jobs are eligible; the run-level endpoint selects completed jobs
   with failed conclusions (`failure`, `timed_out`, `startup_failure`,
   `cancelled`), bounded per run.
3. **Bounded download:** `GitHubAppClient.download_job_log` streams the log with
   a hard byte cap. GitHub's `302` redirect to object storage is followed
   **without** forwarding the `Authorization` header, and redirect URLs must be
   HTTPS (loopback HTTP allowed only for tests). If the download is truncated or
   `Content-Length` exceeds `LOG_MAX_BYTES`, the artifact is rejected and
   nothing is stored.
4. **Sanitise before storage:** bytes are decoded as UTF-8 with replacement,
   ANSI CSI/OSC sequences, C0/DEL control bytes, carriage returns and
   bidi/zero-width characters are removed, and recognised secret patterns are
   replaced with `[REDACTED:<kind>]` (`app/security/redaction.py`,
   `REDACTION_VERSION = "1"`). Redaction is pattern-based and best-effort
   (GitHub/AWS/Slack/Stripe/Google/npm/PyPI tokens, JWTs, private-key blocks,
   `Authorization:`/`Bearer`, credential assignments, URL userinfo, Docker
   `auth`); it cannot detect arbitrary bespoke formats. This limitation is
   recorded in `THREAT_MODEL.md` T10.
5. **Artifact write:** the **redacted** bytes are written to storage under a
   deterministic, server-generated key (`repos/<repository_uuid>/jobs/
   <job_uuid>.log`). Local storage validates keys, resolves the final path and
   rejects traversal or symlink escape, writes via a temporary `0600` file with
   `fsync` + atomic rename. S3 storage applies server-side AES256 encryption by
   default. Raw logs never enter PostgreSQL.
6. **Metadata row:** `workflow_logs` stores only `storage_key`, `size_bytes`,
   `sha256` of the redacted artifact, `redaction_version`, `content_type`,
   `is_truncated`, `fetched_at` and `expires_at`. Re-fetching is idempotent while
   the artifact is fresh unless `force=true`.
7. **Read** (`GET /repositories/{id}/jobs/{job_id}/log`, role >= viewer):
   returns JSON metadata plus redacted `content`, never the `storage_key` or
   storage location; expired artifacts return `410`; content is capped by
   `LOG_RESPONSE_MAX_BYTES` and `content_truncated` reports truncation. The
   response is JSON, so log text cannot become HTML.

`purge_expired_logs` deletes expired artifacts and their rows; a storage delete
failure leaves the row for retry. It is a service function today and is
**Planned** to be scheduled from a worker in Phase 11.

### Endpoints and RBAC

| Endpoint | Minimum role |
|---|---|
| `GET /repositories/{id}/runs` (bounded list, optional `conclusion`) | Viewer |
| `GET /repositories/{id}/runs/{run_id}` (run, jobs, steps, log metadata) | Viewer |
| `GET /repositories/{id}/jobs/{job_id}/log` (redacted content) | Viewer |
| `POST /repositories/{id}/runs/sync` | Developer |
| `POST /repositories/{id}/runs/{run_id}/logs` | Developer |
| `POST /repositories/{id}/jobs/{job_id}/log` | Developer |

Every route resolves the repository through `require_repository_role`; run and
job queries also filter by that repository id, so cross-tenant ids return `404`.

### Tests

- `tests/unit/test_redaction.py`: ten token shapes, private-key blocks,
  assignments/headers/URLs/Docker auth, idempotence, ANSI/OSC/control/bidi
  stripping, line truncation, benign text unchanged.
- `tests/unit/test_log_storage.py`: local round-trip and `0600` permissions,
  key validation, traversal and symlink-escape rejection, missing-file mapping,
  S3 prefix/encryption/body-close behaviour with a fake client, backend config
  validation.
- `tests/unit/test_github_app_client.py`: workflow run/job listing bounds,
  `404` mapping, log redirect without token forwarding, download truncation,
  non-HTTPS redirect rejection, retry behaviour.
- `tests/integration/test_workflows_api.py`: auth/RBAC, cross-tenant `404`s,
  run sync and attempt filtering, malformed payload `502`, suspended
  installation `409`, redaction before storage, idempotent/forced fetch,
  oversized log rejection with no artifact, failed-job selection, per-job
  failure counting, expired log `410`, response cap, line limit, retention
  purge.

## 2.4 Log normalisation and parsing (implemented — Phase 7)

`app/parsing/logs.py` converts the stored redacted log into bounded, structured
signals without an LLM and without executing any log content. It is exposed as
`GET /repositories/{id}/jobs/{job_id}/log/analysis` (viewer role, tenant scoped,
`404` for missing job/log, `410` for expired log).

- **Normalisation:** strips a leading BOM; parses GitHub timestamp prefixes
  (`YYYY-MM-DDTHH:MM:SS[.fraction]Z`, up to 9 fractional digits, truncated to
  microseconds) into UTC timestamps; recognises Actions markers
  (`##[group]`, `##[endgroup]`, `##[error]`, `##[warning]`, `##[notice]`,
  `##[command]`, `##[debug]`, `##[section]`, `##[add-mask]`). Group markers
  maintain a bounded nested section stack; signals record their section.
  `##[add-mask]` payloads are replaced with `[masked]` and never parsed.
- **Signals:** line-anchored observations with kind, line number, timestamp,
  section, bounded excerpt (300 chars) and optional exit code: `error_marker`,
  `test_failure`, `build_error`, `python_exception`, `stack_trace`,
  `dependency_error`, `timeout`, `out_of_memory`, `network_error`, `auth_error`,
  `command_error`, `cancelled`, `error_line`, `exit_code` (non-zero; 137 also
  emits `out_of_memory`). Marker counts, unique exit codes, sections and
  `first_signal_line` are returned.
- **Bounds:** `LOG_MAX_LINES`, `LOG_PARSE_MAX_LINE_CHARS` (default 16,384;
  longer lines are marked `[line truncated]`), at most 500 signals, 1,000
  sections and section-stack depth 64. Truncation is reported via `truncated`
  and `signals_truncated`. Patterns are linear-time over a bounded line.
- **Trust:** log text is data only; no shell/command execution and no network
  calls happen in the parser. Input is the already-redacted artifact.

Parsing is on demand and not persisted. Phase 8 classifies failures from these
signals; Phase 10 will persist evidence/excerpts with line references.

Tests: `tests/unit/test_log_parser.py` (timestamp/marker/section
normalisation, nested sections, pytest failure fixture, traceback/stack frames,
signal patterns incl. lint errors, exit code/OOM, zero exit, `add-mask`
isolation, line and long-line caps, signal cap, empty/benign logs, invalid
bounds) and `tests/integration/test_workflows_api.py` (analysis endpoint RBAC,
tenant scoping, `404`, expired `410`, structured response).

## 2.5 Deterministic failure classification (implemented — Phase 8)

`app/analysis/classification.py` is a pure, deterministic classifier over
`ParsedLog` signals and run/job conclusions. It never calls an LLM, never
executes log content and never invents a cause when evidence is absent or
generic.

- **Inputs:** per-job `JobObservation` (GitHub job id, job name, conclusion,
  optional parsed log) and the run conclusion. Metadata conclusions contribute
  observations even without logs (`timed_out` -> timeout, `startup_failure` ->
  build configuration, `cancelled` -> unknown/cancelled).
- **Outputs:** ranked classifications (`category`, confidence, stable
  `rule_id`, explanation, in-memory evidence anchors), primary category,
  overall confidence, summary and limitations. At most 5 classifications;
  confidence is capped at 0.95 and stored as `NUMERIC(4,3)`.
- **Rules:** all `FailureCategory` values are reachable from specific signals
  (dependency, compiler diagnostics, unit/integration tests, lint tool output,
  build tooling, environment/command errors, network, authentication, OOM/exit
  137, timeout). Generic signals (`##[error]`, bare error line, non-zero exit
  code), cancellation, exception-only logs, missing logs and signal-less logs
  produce `unknown` with low confidence and an explicit rule id.
- **Precedence/ties:** confidence descending, then fixed category priority,
  then category name. Same-line `lint_error`/`dependency_error` suppresses a
  duplicate generic `build_error` classification.
- **Explanations:** contain only deterministic counts, signal kinds, job count
  and line numbers; untrusted log excerpts are never copied into explanations.
  Excerpts remain in `ClassificationEvidence` for Phase 10.
- **Bounds:** classifier works on bounded parser output; truncation/signal-cap
  limitations are surfaced in the report summary. No extra regexes run over raw
  logs in the classifier.
- **Persistence:** `app/services/investigations.py` writes
  `investigation_jobs` (running -> completed, attempt increment),
  `investigation_reports` and `failure_classifications`; expired stored logs
  are skipped and noted. Idempotent by `(workflow_run_id)` unless `force=true`.
- **Endpoints:** `POST /repositories/{id}/runs/{run_id}/investigation`
  (developer, optional `force`) and `GET` (viewer) return the report with no
  storage keys or raw log content. Repository/run resolution is tenant-scoped;
  cross-tenant ids return `404`.
- **Tests:** `tests/unit/test_classification.py` (all categories, unknown
  cases, precedence, same-line suppression, integration detection, multi-job
  confidence, sorting, metadata conclusions, truncation limitations, no excerpt
  echo, bounds) and `tests/integration/test_investigations_api.py` (persistence,
  idempotency/force, stored-log classification, RBAC, tenant `404`, timeout
  metadata, expired log, classification replacement).

## 2.6 Historical comparison (implemented — Phase 9)

`app/analysis/comparison.py` compares a target run snapshot with a baseline run
snapshot deterministically; `app/services/comparisons.py` selects baselines and
persists plans.

- **Baseline selection:** repository/workflow scoped, earlier completed runs
  only, ordered by `(created_at, github_run_id)`: `previous_success` (any
  branch), `previous_failure` (any branch), and `same_branch_success` only when
  it differs from `previous_success`. Cross-repository/cross-tenant runs are
  never selected; no baseline produces an explicit `baseline_available: false`
  comparison.
- **Signals:** conclusion changes, newly failing/passing jobs, added/removed
  jobs, failed steps, duration delta/ratio (`>= 1.5x` anomaly), new/resolved/
  shared failure signal kinds and counts.
- **Data minimisation:** comparison summaries/details contain counts, job/step
  names, conclusions, durations and signal kinds only; log excerpts, raw log
  content and storage keys never enter comparison output. Summary job lists are
  capped at 20 names.
- **Bounds/limitations:** at most 50 jobs per run, 20 baseline job logs parsed
  per baseline, one baseline per comparison type; only stored redacted logs are
  parsed. Expired/unreadable/missing/truncated logs and caps are recorded as
  limitations instead of failing the report.
- **Persistence:** `historical_comparisons` rows (type, baseline run FK,
  summary, JSONB details, limitations) are written in the same transaction as
  the report and replaced on forced reclassification.
- **API:** included in `GET/POST /repositories/{id}/runs/{run_id}/investigation`
  with existing viewer/developer RBAC and tenant scoping.
- **Tests:** `tests/unit/test_comparison.py` and
  `tests/integration/test_comparisons_api.py`.

## 2.7 Evidence and root-cause hypotheses (implemented — Phase 10)

`app/analysis/hypotheses.py` is pure and deterministic: it turns the
classification result, comparison plans and failed-step metadata into evidence
drafts and ranked hypotheses. No LLM is used.

- **Evidence types/sources:** redacted log excerpts from classification
  evidence (`log`; `error_message`/`stack_trace`; job id, line number), metadata
  conclusions (`metadata`; timeout/startup failure/cancellation), failed steps
  (`metadata`; `failed_step`; job + step ids; relevance 0.5) and comparison
  duration anomalies (`comparison`; `duration_anomaly`; relevance 0.6).
- **Data minimisation:** messages come from already-redacted stored logs and
  parser excerpts (parser caps excerpts at 300 chars), are stripped of control
  characters and capped at 500 chars. Storage keys and raw log bodies are never
  stored in evidence. Hypothesis descriptions/recommendations use fixed
  templates + classifier explanations and never echo log excerpts.
- **Bounds/ordering:** 25 evidence items per classification, 20 failed-step
  items, 100 evidence items total, 5 hypotheses; duplicates merged by key with
  highest relevance; deterministic ordering.
- **Links:** `hypothesis_evidence` rows currently use `supports` only, grouping
  evidence by category; failed-step links are restricted to the same job;
  duration-anomaly links only to timeout/resource-exhaustion hypotheses; the
  `unknown` hypothesis links all evidence. `contradicts` is supported by the
  schema for future rules.
- **Persistence:** `app/services/investigations.py` writes `evidence_items`,
  `root_cause_hypotheses` and `hypothesis_evidence` in the investigation
  transaction; forced reclassification deletes and replaces them. `workflow_log_id`
  is stored on log evidence for traceability and not exposed in API responses.
- **API:** report responses include `evidence` and `hypotheses` with tenant
  scoping and viewer/developer RBAC; no migration required.
- **Tests:** `tests/unit/test_hypotheses.py` (evidence mapping, links, bounds,
  sanitisation, determinism, honest unknown) and
  `tests/integration/test_evidence_api.py` (persistence/response, id wiring,
  forced replacement, metadata-only cases, expired log, tenant isolation).
- **LLM:** no LLM adapter is implemented; the engine works fully without one.
  Any future adapter must be opt-in, receive only persisted redacted evidence,
  have no tools, and must never override deterministic outputs.

Investigation execution is synchronous in `inline` mode and offloaded to Celery workers in `celery` mode (see 2.8).

## 2.8 Investigation orchestration (implemented — Phase 11)

Celery 5.7 + Redis 6 are used for **queueing only**; PostgreSQL
`investigation_jobs` is the source of truth for job state and results
(`result_backend=None`, `task_ignore_result=True`).

- **Settings and validation:** `ORCHESTRATION_BACKEND=inline|celery`,
  `REDIS_URL` (`SecretStr`; `redis://`/`rediss://`, non-empty host, valid port,
  no whitespace/control characters; hidden in repr/errors),
  `CELERY_TASK_QUEUE` (regex `[a-z0-9][a-z0-9_-]{0,63}`),
  `CELERY_TASK_ALWAYS_EAGER`, retry/timeout/recovery/purge bounds. Eager mode
  is rejected in production; production requires Celery plus `REDIS_URL`;
  Celery requires `REDIS_URL` unless eager. Cross-field checks enforce retry
  base <= max, soft < hard and stale > hard.
- **Broker hardening:** Redis 7 container bound to `127.0.0.1:6379`,
  password-protected (`--requirepass` via `REDIS_PASSWORD`), AOF persisted,
  healthchecked and on a named volume. Celery uses JSON-only
  serializer/content, UTC, `task_acks_late`, `task_reject_on_worker_lost` and
  `worker_prefetch_multiplier=1`. No pickle, no result backend, no arbitrary
  command execution in task payloads.
- **Task inputs:** Celery tasks accept only a run UUID, a `force` boolean and a
  task id. A worker task never creates durable job state: it returns
  `not_queued` (and logs nothing sensitive) when no job row exists or the job
  is already in a final state. A stray or forged broker message cannot trigger
  a report or overwrite a completed/failed job.
- **Durable state machine:** API/webhooks insert a `QUEUED` row with a fresh
  task id and commit before publishing. Duplicate enqueue/webhook deliveries
  are idempotent. Forcing while a fresh `RUNNING` job exists returns `409`.
  Workers lock the job row (`FOR UPDATE`), skip concurrent attempts and
  final-state jobs, and only a manual forced synchronous request (`task_id=None`)
  can rerun a completed job; broker redelivery of a completed job never
  re-runs it even with `force`.
- **Failures/retries:** failed attempts increment `failure_count` and return to
  `QUEUED` with bounded exponential Celery retries (`retry_delay_seconds`,
  capped) until `max_attempts`, then `FAILED` with the generic
  `investigation_failed` code/message. Exception text, stack traces and broker
  details are never persisted or returned. Stale `RUNNING` jobs are counted as
  failed attempts and requeued or marked `FAILED` (`stale_timeout`) at the
  limit; stale `QUEUED` jobs are re-published with fresh task ids.
- **Broker outage:** publish failure marks the durable job `QUEUED` with
  `task_id=None` and `queue_unavailable` (generic message) and never fails a
  webhook delivery; recovery re-publishes stuck queued jobs.
- **Scheduling:** Celery Beat runs `purge-expired-logs` (bounded batches,
  deletes storage artifacts and expired `workflow_logs` rows) and
  `recover-stale-investigations` (stale running/queued jobs). Recovery commits
  its plan before publishing tasks.
- **Auto-enqueue policy:** completed `workflow_run` events with a failed
  conclusion enqueue investigations only when Celery is enabled, repository
  `monitoring_enabled` is true, and the installation is not suspended. Tasks
  are published after the webhook transaction commits.
- **API/authorization:** `POST .../investigation/queue` requires `developer`
  (`202`, idempotent; `503 orchestration_not_configured` inline or dispatcher
  absent; `409` forced while running); `GET .../investigation/status`
  requires `viewer`. Both are tenant-scoped (`404` for other tenants).
  `InvestigationJobOut` exposes status/timestamps/attempts/error codes and
  messages but never `task_id` or secret-shaped fields.
- **Tests:** `tests/unit/test_orchestration.py`,
  `tests/integration/test_orchestration_jobs.py`,
  `tests/integration/test_orchestration_api.py`,
  `tests/integration/test_webhooks.py`, `tests/unit/test_config.py`.
- **Known limits:** local Redis has no TLS (loopback-only); production Redis
  must use `rediss://` on a private network (Phase 17); rate limiting remains
  planned (Phase 15); one queue for all task classes; no audit events/actor
  attribution yet.

## 2.9 Frontend and CSRF protection (implemented — Phase 12)

### CSRF model

Cookie-authenticated mutations use a stateless, session-bound CSRF header:

1. After login the SPA calls `GET /api/v1/auth/csrf` (authenticated, viewer
   role). The response is `204` with `Cache-Control: no-store` and the token
   only in the `X-CSRF-Token` header.
2. The token is `HMAC-SHA256(SECRET_KEY, "csrf:" + raw_session_cookie)`
   (`app/security/csrf.py`). No database table is needed, and rotating
   `SECRET_KEY` invalidates outstanding tokens.
3. `CSRFMiddleware` (`app/api/middleware.py`) allows safe methods
   (`GET`/`HEAD`/`OPTIONS`) and requests without a session cookie (those fail
   `401` from the auth dependency). Any unsafe method (`POST`/`PUT`/`PATCH`/
   `DELETE`) carrying a session cookie must present a matching `X-CSRF-Token`
   header, compared in constant time; otherwise it returns
   `403 csrf_failed` using the standard error envelope.
4. `POST /api/v1/webhooks/github` is explicitly exempt because it is verified
   by HMAC over the raw body and never authenticates with a session cookie.
5. The SPA keeps the token only in module memory (`frontend/src/api/client.ts`),
   attaches it to unsafe requests, and refreshes/retries once on
   `403 csrf_failed`. It never writes tokens or user data to `localStorage` or
   `sessionStorage`.
6. CORS exposes `X-CSRF-Token` for allowed origins; wildcard origins are
   rejected at startup. Defence in depth retains `SameSite=Lax`, JSON bodies,
   and `extra="forbid"` request schemas.

Why not double-submit cookies or a server-side token table: the HMAC header
needs no extra state, is unreadable to cross-site scripts because the session
cookie is `HttpOnly` and the endpoint response is protected by the same-origin
policy, and cannot be forged without `SECRET_KEY`. See
`docs/adr/0005-frontend-and-csrf.md`.

### Frontend rendering and URL safety

- React 19 + TypeScript + Vite SPA; no UI framework, no CDN assets, no
  `dangerouslySetInnerHTML` anywhere. Logs, parsed signal excerpts, evidence
  messages, report summaries, hypotheses, comparisons and repository metadata
  render as escaped text nodes.
- External links are allowlisted: `https://github.com` / `https://www.github.com`
  for run links and GitHub App install URLs, and
  `https://avatars.githubusercontent.com` for avatars
  (`frontend/src/lib/security.ts`). Non-HTTPS, `javascript:`, host-spoofed and
  arbitrary URLs are rejected.
- Role gating in the UI only disables/hides controls; the API enforces RBAC and
  tenant isolation on every request. Cross-tenant resources return `404`.
- Session identity is loaded from `GET /api/v1/auth/me`; a `401` anywhere
  clears local identity via the `cifi:unauthorized` event.
- The dev server proxies `/api` and `/health` to the backend so the browser
  stays same-origin. Separate-origin deployments must set
  `CORS_ALLOW_ORIGINS` and build with `VITE_API_BASE_URL`.
- **Planned (Phase 17):** static hosting for `frontend/dist` with a restrictive
  `Content-Security-Policy` and the same defensive headers as the API; the API
  already sends its own CSP and headers.

### Tests

- Backend: `tests/integration/test_auth.py` covers CSRF issuance (204,
  `no-store`, 64-char header, not equal to the session cookie), missing/wrong
  token `403`, safe `GET` allowance, valid token acceptance, and webhook
  exemption; all cookie-authenticated integration fixtures obtain and send the
  header.
- Frontend: `src/api/client.test.ts` (CSRF header only on unsafe requests,
  single refresh/retry on `csrf_failed`, error envelope parsing, logout clears
  token, no browser storage), `src/lib/security.test.ts` (URL allowlists),
  `src/App.test.tsx` (login entry, CSRF header on monitoring toggle, viewer
  controls disabled, queue-to-inline fallback, report/log rendering with
  escaped `<script>`, log analysis and stored-log viewing, viewer report view).
- Browser E2E: `frontend/e2e/app.spec.ts` (`npm run test:e2e`) runs real
  Chromium against an isolated stack (database `cifi_e2e`, uvicorn in Celery
  mode, a real Celery worker on an isolated Redis queue, Vite). It verifies
  the unauthenticated redirect to `/login`, CSRF-protected monitoring toggle,
  report/comparison/log rendering, hostile `<script>`/`<img onerror>` log
  markup kept as literal text with no script execution, queued investigation
  completed by the real worker, viewer read-only controls, sign-out and empty
  `localStorage`/`sessionStorage`. Tests authenticate with seeded server-side
  sessions only (no production bypass) and never call live GitHub. Production
  static-hosting CSP/headers remain **Planned** (Phase 17).

## 3. Transport and HTTP hardening (implemented)

| Control | Detail |
|---|---|
| Security headers | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin` |
| CSP | `default-src 'none'; frame-ancestors 'none'` on API responses; docs pages excluded. Static SPA hosting CSP is **Planned** (Phase 17) |
| HSTS | `max-age=63072000; includeSubDomains` when `ENVIRONMENT=production` |
| CORS | Deny-by-default; explicit origin allowlist via `CORS_ALLOW_ORIGINS`; `*` rejected at startup because credentials are allowed |
| Request IDs | `X-Request-ID` accepted only if `[A-Za-z0-9._-]{1,64}`, otherwise generated; echoed on all responses including 404/413; attached to log records via `ContextVar` |
| Body limit | `MAX_REQUEST_BODY_BYTES` (default 1 MB); checks `Content-Length` and counts chunked bytes; returns `413` envelope |
| CSRF | Per-session HMAC `X-CSRF-Token` required on cookie-authenticated unsafe methods (`403 csrf_failed`); webhook HMAC endpoint exempt; token issued in response header with `no-store` |
| Docs exposure | `/docs`, `/redoc`, `/openapi.json` disabled by default in production; `DOCS_ENABLED` overrides |
| Error responses | Uniform envelope; validation errors stripped to location/message/type; unexpected exceptions return generic 500 and are logged server-side |
| Secrets | `DATABASE_URL`, `GITHUB_OAUTH_CLIENT_SECRET`, `SECRET_KEY`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_WEBHOOK_SECRET` and `LOG_S3_SECRET_ACCESS_KEY` are `SecretStr`; settings validation uses `hide_input_in_errors=True`; `SECRET_KEY` (>= 32 chars) is required in production and whenever OAuth is configured; `GITHUB_WEBHOOK_SECRET` is required in production when the GitHub App is configured |

## 4. Database security (implemented)

- All application SQL goes through SQLAlchemy Core/ORM parameter binding.
- Constraints enforce invariants in the database: unique webhook delivery IDs,
  one investigation job per run attempt, confidence/relevance range checks,
  enum check constraints, foreign-key cascades.
- Session and OAuth-state tokens stored only as SHA-256 hashes.
- PostgreSQL runs in Docker bound to `127.0.0.1:5432` for local development.
- **Planned (Phase 17):** separate least-privilege runtime DB role vs migration
  role; TLS to PostgreSQL; encrypted backups.

## 5. Planned controls (not implemented yet)

| Area | Control | Phase |
|---|---|---|
| Rate limiting | Redis-backed limits on login, callbacks, webhooks, API | 15 |
| Logs / evidence | Evidence retention review (frontend rendering is implemented as text) | 15 |
| Frontend hosting | Static SPA serving with restrictive CSP and security headers | 17 |
| Investigation | Deterministic engine authoritative; LLM adapter has no tools and only sees redacted evidence | 10 |
| Containers | Non-root, read-only rootfs, `cap_drop: ALL`, Trivy scans | 17 |
| CI/CD | Gitleaks, Semgrep, Bandit, pip-audit, npm audit, Dependabot, pinned Actions | 18 |

## 6. Verification commands

```bash
cd backend
uv run ruff check app tests
uv run mypy app
uv run pytest                       # skips DB tests without TEST_DATABASE_URL
uv run alembic check                # models and migrations agree
TEST_DATABASE_URL=... uv run pytest # full suite
uv run --with pip-audit pip-audit
uvx bandit -r app

cd ../frontend
npm run typecheck
npm run lint
npm test
npm run build
npm audit --audit-level=high
# Requires Compose PostgreSQL/Redis and Playwright Chromium:
npm run test:e2e
```
