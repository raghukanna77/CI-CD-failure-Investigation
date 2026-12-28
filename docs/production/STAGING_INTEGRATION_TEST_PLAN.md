# Staging Integration Test Plan

**Status:** **Not executed.** Every live/staging case below is blocked by the
owner-provisioned staging host, credentials and infrastructure in
[STAGING_DECISION.md](STAGING_DECISION.md). This plan does not claim any live
validation. Only the repository's automated tests/CI baseline (recorded in
[PHASE_23_INITIAL_AUDIT.md](PHASE_23_INITIAL_AUDIT.md) and the final report)
has been observed.

Use this plan to exit Phase 23 live validation and update
[PRODUCTION_READINESS_MATRIX.md](../../PRODUCTION_READINESS_MATRIX.md) with
evidence. Run against isolated staging data only; never use production
credentials, customer repositories/data, or real customer logs. Record
redacted outputs (no tokens, cookies, secrets, signatures, PEMs or raw private
logs); a command or config file alone is not verification—capture the observed
result.

Related setup documents:
[GITHUB_APP_SETUP.md](GITHUB_APP_SETUP.md),
[STAGING_SECRETS_CHECKLIST.md](STAGING_SECRETS_CHECKLIST.md),
[S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md),
[BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md),
[OBSERVABILITY_READINESS.md](OBSERVABILITY_READINESS.md),
[CONTAINER_RELEASE_STRATEGY.md](CONTAINER_RELEASE_STRATEGY.md).

## 1. Preconditions and evidence handling

- [ ] Owner approval recorded for staging option, budget, hostname, data policy
      and public staging window.
- [ ] Staging host/DNS/TLS/ingress ready; only HTTPS 443 public; external
      ingress denies `/metrics`; HTTP redirects to HTTPS; HSTS configured at
      TLS terminator.
- [ ] Staging OAuth App, GitHub App, webhook secret, DB/Redis passwords,
      `SECRET_KEY`, optional S3 bucket and metrics token provisioned in the
      owner-controlled store; checklist complete.
- [x] GitHub repository settings enabled (owner-reported 2026-12-27):
      Dependency graph (independently corroborated by public
      `/dependency-graph/sbom` `200` and dependency-graph update runs),
      Dependabot alerts/security updates, secret scanning/push protection, and
      branch protection with six required checks plus force-push/deletion
      blocking. Branch protection and the other security toggles remain
      owner-reported only (unauthenticated API `401`).
- [ ] Post-enablement repository verification: confirm dependency-review
      passes on a benign/Dependabot pull request, and independently confirm
      branch protection/security settings with repository-admin access.
- [ ] Controlled GitHub test organization/user and test repository prepared
      (synthetic commits/workflows; no real secrets). A failing workflow and an
      unfixed/vulnerable-looking test fixture are available for log redaction
      checks, using explicitly fake test tokens only.
- [ ] A baseline commit/image ID recorded (expected: reviewed commit
      `5ff53f7` or later approved commit; see
      [CONTAINER_RELEASE_STRATEGY.md](CONTAINER_RELEASE_STRATEGY.md)).
- [ ] Evidence folder for the staging run created in an owner-controlled,
      access-restricted location (outside the repository or git-ignored) with
      secret redaction applied before saving. Do not commit evidence containing
      sensitive data.

**Operator safety:** use placeholders in commands; source secrets into the
shell only from the owner-controlled environment where necessary; avoid
`set -x`, `echo $SECRET`, `docker compose config` printed output and browser
devtools screenshots containing cookies/tokens. If a secret leaks into
evidence, delete it, rotate it and follow the incident checklist.

## 2. Test matrix (all cases not executed)

Each case: **ID / Steps / Expected / Evidence / Status**.

### T0 — Deployment, startup and ingress baseline

| ID | Steps | Expected | Evidence to capture | Status |
|---|---|---|---|---|
| T0.1 | On approved host with owner env: validate config (`docker compose --env-file .env.production -f docker-compose.prod.yml config >/dev/null`), build/up, `ps -a` | Compose config exit 0; images build; `migrate`/`db-init` exit 0; `postgres`/`redis` healthy; `api`/`worker`/`frontend` healthy; `beat` up | Redacted `ps -a` state; commit/image IDs; migrate head; no secret output | Not executed |
| T0.2 | `curl -fsS https://<staging-host>/health` and `/health/ready`; also loopback check if permitted | `/health` 200 liveness; `/health/ready` 200 with database check true; JSON safe, no internal details | Redacted JSON/status/headers | Not executed |
| T0.3 | `curl -sS -D - https://<staging-host>/ -o /dev/null` and HTTP :80 redirect | TLS valid; HSTS present from terminator; CSP/security headers present; HTTP redirects 301/308 to HTTPS; only intended ports public | Header excerpt (no cookies) | Not executed |
| T0.4 | `curl -i https://<staging-host>/metrics`; direct internal scrape without/wrong/good bearer token when metrics enabled | Public `/metrics` 404/denied at frontend+ingress; internal disabled -> 404, enabled no/wrong token -> 401, good token -> 200 with `Cache-Control: no-store`; token never in URL/logs | Status codes; redacted logs | Not executed |
| T0.5 | Check `/docs`, `/redoc`, `/openapi.json` through ingress | API docs disabled/not exposed (`DOCS_ENABLED=false`); SPA fallback must not expose API docs | Status/body evidence | Not executed |
| T0.6 | Inspect running container users/filesystems/capabilities and DB ports | api/worker/beat uid 10001, frontend uid 101, read-only rootfs, `cap_drop ALL`, `no-new-privileges`, no Docker socket/host bind mounts except approved PEM/log data; Postgres/Redis no host port | Redacted inspect fields | Not executed |
| T0.7 | Run database runtime-role probes from `docs/deployment/README.md` on staging DB | `cifi_app` DML works; audit UPDATE/DELETE/TRUNCATE and schema CREATE denied; alembic writes denied | Query outputs (no passwords) | Not executed |

### T1 — GitHub OAuth login, session and CSRF

| ID | Steps | Expected | Evidence | Status |
|---|---|---|---|---|
| T1.1 | Open `https://<staging-host>/` unsigned-in | Redirects/renders login page with "Sign in with GitHub"; no auth/session data in local/session storage; no CSP violations | Browser note/screenshot without cookies | Not executed |
| T1.2 | Click login; complete GitHub consent as test user | OAuth state cookie+DB validated; callback exchanges code; profile/email read; redirect to `FRONTEND_URL`; session established; OAuth token encrypted at rest (DB shows ciphertext, not raw token) | Redacted DB query (no token) + browser outcome | Not executed |
| T1.3 | Inspect session cookie | `HttpOnly`, `Secure`, `SameSite=Lax`, appropriate path; session ID opaque/hashed in DB; CSRF token only in `X-CSRF-Token` response header/module memory | Cookie attribute flags (no value); DB hashed token evidence | Not executed |
| T1.4 | Replay OAuth callback with reused/invalid state | Callback rejected safely (no login/session); single-use state cannot be reused | Status/error evidence | Not executed |
| T1.5 | Send unsafe request (e.g. PATCH workspace alias / member role mutation with a valid test user) without or with wrong `X-CSRF-Token`; then with valid token | Missing/wrong CSRF -> 403 `csrf_failed`; valid token -> succeeds; token refresh after 403 retry works per UI client | Request/response status/error code | Not executed |
| T1.6 | Logout, then access authenticated route | Session revoked/cleared; subsequent access 401/redirect login; cookie cleared | Status/browser evidence | Not executed |
| T1.7 | Verify unauthenticated/problem endpoints return safe errors; check logs | No token/cookie/secret in logs or error responses; OAuth failures safe | Log excerpt (redacted) | Not executed |

### T2 — GitHub App installation, ownership and repository sync

| ID | Steps | Expected | Evidence | Status |
|---|---|---|---|---|
| T2.1 | As test org admin, start install from GitHub integration; complete on controlled org/repo selection | Install URL uses `GITHUB_APP_SLUG`; state bound to user+org; callback validates state; GitHub `/user/installations` confirms access; installation linked; redirect to frontend GitHub page; selected repositories synced | Redacted installation/repo list; audit event `github.installation_linked` | Not executed |
| T2.2 | Try to claim an installation ID not accessible to a second test user / expired state / non-admin org member | Non-admin cannot start; inaccessible installation rejected; expired/reused state rejected; no link created | Error codes/audit evidence | Not executed |
| T2.3 | Attempt to link same installation to a second organization | Rejected (`ConflictError`) and existing link preserved | Error/audit evidence | Not executed |
| T2.4 | Re-sync installation from UI/API | Repository list refreshed; deselected repos removed locally; installation/token calls succeed; no cross-tenant mixing | Diff/evidence redacted | Not executed |
| T2.5 | Suspend, unsuspend, uninstall App on GitHub; remove/add repo from installation | `installation`/`installation_repositories` webhooks update local state (suspended timestamp, deletion/unlink, repo add/remove); uninstall/link cleanup safe | DB/audit/webhook delivery evidence | Not executed |
| T2.6 | Inspect GitHub App permissions/setup in GitHub settings | Only Actions read-only + Metadata read-only; required events subscribed; callback/setup/webhook URLs exactly match staging; SSL verification on | Settings screenshot with no secrets | Not executed |
| T2.7 | Trigger installation token expiry/refresh behavior if feasible (or restart API) | Cached token refreshed with margin; app JWT RS256 works; private key never logged/returned | Redacted logs/behavior | Not executed |

### T3 — GitHub webhook ingestion, security and idempotency

| ID | Steps | Expected | Evidence | Status |
|---|---|---|---|---|
| T3.1 | Create/trigger App ping delivery from GitHub UI | Signature valid; endpoint 2xx; webhook delivery recorded processed; no payload/secret in logs | Delivery record fields/status; redacted logs | Not executed |
| T3.2 | Trigger failing workflow run on controlled monitored repo with Celery enabled | `workflow_run` delivery processed; run/job upserted; durable investigation job enqueued; worker executes and report available; audit event recorded | Run/report/job statuses; webhook record | Not executed |
| T3.3 | Redeliver same GitHub delivery ID (or resend identical signed request in test) | Delivery idempotent: no duplicate state change/job; duplicate logged safely | Delivery count/job count unchanged | Not executed |
| T3.4 | Send request with missing/wrong signature, wrong prefix, oversized body, unsigned event; with secret unset in an isolated check if feasible | Missing/wrong signature rejected; body limit enforced; unsigned rejected (503 when unset, else signature failure); no payload processed | Status/error evidence; no signature/secret printed | Not executed |
| T3.5 | Send a signed malformed payload using a controlled test client | Recorded as failed delivery with field names only; no payload value/sensitive data in error/logs; acknowledged safely so GitHub stops retry | Delivery record + redacted log | Not executed |
| T3.6 | Verify `installation_repositories` add/remove, `workflow_job` upsert, unknown event ignored and ping processed | Each event matches handlers; unknown event recorded ignored without error; no unrelated event subscribed | Webhook records/DB state | Not executed |
| T3.7 | Simulate unexpected handler error (controlled test data/config) | Transaction rolls back delivery row; GitHub retry can process again later; no partial state; failure observable | Delivery/retry/state evidence | Not executed |

### T4 — Workflow sync, log retrieval, redaction and storage

| ID | Steps | Expected | Evidence | Status |
|---|---|---|---|---|
| T4.1 | Sync runs/jobs from controlled repo via GitHub App; include a failing job with synthetic fake secret string in its workflow log | Pagination/fetch bounds respected; job metadata mapped correctly; no cross-repo/tenant mixing; sync records bounded | Sync result summary; no raw logs in DB | Not executed |
| T4.2 | Fetch job log; inspect stored artifact and API/UI display | Log sanitized/redacted before storage; fake secret shape replaced `[REDACTED:...]`; ANSI/control/bidi stripped; size/line limits enforced; DB stores metadata/storage key only; hostile HTML rendered text| UI/API behavior; DB metadata check; stored object check (redacted) | Not executed |
| T4.3 | Request log with expired `expires_at` or missing artifact | Safe not-found/expired behavior; no storage key/path leakage; parse limitations note expired logs | API response evidence | Not executed |
| T4.4 | If `LOG_STORAGE_BACKEND=local`: verify shared `log_data` volume works from API and worker, files are 0600/owned by uid 10001 inside volume | Both services read/write; container writes succeed; no host bind mount beyond approved volume | Inspect/evidence | Not executed |
| T4.5 | If `LOG_STORAGE_BACKEND=s3`: execute [S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md) section 4 | Object save/read/delete/purge work on real bucket; SSE observed; bucket private; metadata only in DB; purge failure retries safely | Bucket/DB/log evidence (redacted) | Not executed |

### T5 — Durable investigation pipeline and worker recovery

| ID | Steps | Expected | Evidence | Status |
|---|---|---|---|---|
| T5.1 | Trigger investigation via API and via failed webhook on controlled run | Job persisted in PostgreSQL; Celery worker on `investigations` queue executes; status transitions durable; deterministic classification/comparison/evidence/hypotheses/report complete | Job/report evidence; worker logs with correlation ids | Not executed |
| T5.2 | Inspect request/task correlation across API/webhook -> worker logs | Same request/correlation ID propagated in Celery headers; structured JSON logs include safe fields; no secrets/payloads | Redacted log correlation excerpt | Not executed |
| T5.3 | Stop/restart worker mid-job or simulate failure (controlled staging test) | Job retries within bounded attempts/timeouts; stale job recovery via Beat (`recover_stale_investigations`) requeues; terminal failure state safe and bounded; idempotent duplicate execution safe | Job timeline/DB state/worker logs | Not executed |
| T5.4 | Stop Redis briefly, then restore and restart worker/beat | PostgreSQL jobs remain durable; stale queued/running jobs requeued by recovery task; rate-limit fallback/in-process behavior documented; no data loss in Postgres | Job recovery evidence; redacted logs | Not executed |
| T5.5 | Let Beat run expired-log purge schedule (or invoke task in controlled staging) | Expired logs deleted in bounded batches; metadata removed; delete failures retained for retry | Purge evidence | Not executed |

### T6 — Backup, restore, rollback and disaster recovery

| ID | Steps | Expected | Evidence | Status |
|---|---|---|---|---|
| T6.1 | Take an encrypted/off-host staging PostgreSQL backup per [BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md); restore into scratch DB; verify schema/head/row counts and smoke query; drop scratch DB | Restored 21 tables including `alembic_version`; alembic head matches applied migrations; sample data readable; no secret exposure | Backup checksum metadata (no secrets); restore output; scratch verification | Not executed |
| T6.2 | Restore destructive path only if safe in isolated staging, or rehearse procedure: stop writers -> restore -> re-run db-init -> start -> smoke login/run/report | Runtime grants restored; API/worker/beat healthy; login read endpoints work; data as expected | Step evidence | Not executed |
| T6.3 | Verify `SECRET_KEY` + secret store backup/escrow procedure | Restoring DB with same `SECRET_KEY` allows stored encrypted OAuth tokens to decrypt; losing/rotating key recovery path documented | Procedure verification (no secret values) | Not executed |
| T6.4 | If S3 selected: verify object backup/versioning/lifecycle recovery and local `log_data` backup plan | Log artifacts recoverable per approved policy; DB metadata and objects consistent | Policy/object evidence | Not executed |
| T6.5 | Rollback deployment: record current commit/image digest, deploy previous known-good commit/image, run health/smoke/login/worker check; then redeploy current | Rollback succeeds within agreed time; schema compatibility verified or backup restore used; no data loss beyond accepted RPO | Commit/image IDs; health/smoke evidence | Not executed |
| T6.6 | Failure checks: stop PostgreSQL; then stop Beat/worker/Redis in controlled order | `/health` stays 200 while DB down; `/health/ready` 503 and recovers 200; frontend SPA still serves; worker/beat restart reconnect; no unsafe error details | Status/log evidence | Not executed |

### T7 — Security, RBAC and abuse controls

| ID | Steps | Expected | Evidence | Status |
|---|---|---|---|---|
| T7.1 | Create two organizations/test users; verify cross-tenant resource IDs return 404 and role restrictions (viewer/developer/admin/owner) enforced by API independent of UI | Tenant isolation/existence hiding and RBAC return expected 403/404; audit rows recorded for denied/sensitive actions | Status/audit evidence (IDs redacted) | Not executed |
| T7.2 | Burst auth/mutation/read/webhook buckets over configured limits from one client with trusted/untrusted forwarded headers | `429 rate_limited` with `Retry-After`; trusted proxy hop count keys correctly; spoofed `X-Forwarded-For` ignored unless trusted; Redis counters used; Redis failure falls back safely with warning/metric | Status/headers/redacted logs | Not executed |
| T7.3 | Inspect security headers/CSP on HTML/API responses; test hostile log text XSS and external link/avatar allowlist | Headers/CSP present; untrusted log markup rendered as text, no script execution; only allowed external image host; no inline script/style violation | Browser console/notes | Not executed |
| T7.4 | Run Gitleaks/secret check on repo history + verify no staging secrets appear in images/container env/logs/CI artifacts; confirm `.env.production` ignored and mode 600 | No secret leaks; test-only CI credentials remain ephemeral; no staging secrets in git/CI/logs | Scan result summary | Not executed |
| T7.5 | Verify audit log read access restricted to org admin/owner; runtime DB role cannot mutate/delete audit rows | RBAC + DB grants verified | Query/API evidence | Not executed |
| T7.6 | Confirm `/metrics` not publicly reachable; docs disabled; TLS/HSTS present; no unnecessary ports exposed; Redis/Postgres internal | Security boundary matches [STAGING_DECISION.md](STAGING_DECISION.md) | Port/header/status evidence | Not executed |

### T8 — Observability and operational readiness

| ID | Steps | Expected | Evidence | Status |
|---|---|---|---|---|
| T8.1 | Inspect structured production logs across API/webhook/worker/beat | JSON lines with `request_id`; redacted/bounded fields; no tokens/cookies/payloads/raw logs/private key; health/metrics probe noise excluded | Redacted sample lines | Not executed |
| T8.2 | Scrape `/metrics` internally with bearer; check key series and restart behavior | Metrics return 200; series bounded (HTTP, rate limit, readiness, webhook, investigations, logs purged); per-process reset after restart as documented; no labels with secrets/IPs/user IDs | Metric sample (bounded) | Not executed |
| T8.3 | Review decision for centralized logs/tracing/alerting ([OBSERVABILITY_READINESS.md](OBSERVABILITY_READINESS.md)) | Owner records accepted baseline or approved platform integration; if platform enabled, verify logs searchable/retention, alerts fire on readiness/webhook/job/backup failures and on-call ownership documented | Decision record + alert evidence | Not executed |
| T8.4 | Verify worker/beat health/restart behavior and backup/monitoring hooks | Worker healthcheck passes; beat singleton understood; operator can see failed purge/stale recovery; alerts/logs catch failures | Evidence from ps/logs | Not executed |

### T9 — Cleanup and teardown (after evidence captured)

| ID | Steps | Expected | Evidence | Status |
|---|---|---|---|---|
| T9.1 | Revoke staging OAuth/App credentials, uninstall test App, delete webhook/DNS/TLS/staging resources per owner decision | No staging credentials or public endpoints remain; test org/repository unaffected or cleaned per owner; evidence retained securely | Teardown checklist | Not executed |

## 3. Exit criteria and evidence record template

**Exit criteria (all required for live staging sign-off):**

- T0–T9 critical/security cases pass and are recorded with redacted evidence;
  any failure is triaged with a fix + regression test or explicit owner risk
  acceptance.
- No secret appears in logs, artifacts, repo, images or evidence; staging data
  policy respected.
- Backup/restore drill and rollback each have observed success evidence (not
  just commands).
- Matrix rows are updated only with actual evidence; live validation rows can
  move from **IMPLEMENTED — LIVE VERIFICATION PENDING** to **VERIFIED COMPLETE**
  only after their acceptance criteria are met.
- Deferred production-hardening items (automated offsite backups, secret
  manager, centralized observability/alerting, datastore TLS/ACLs, registry
  signing/CD, audit retention, tenant quotas, coverage gate) are either
  implemented or explicitly owner-accepted with residual risk before claiming
  production release readiness.

**Evidence record template (fill during actual run, do not fabricate):**

| Field | Value |
|---|---|
| Staging run date / operator | `<YYYY-MM-DD> / <operator>` |
| Approved commit / image IDs | `<commit-sha> / <image-ids-or-digests>` |
| Environment (host/provider/domain) | `<staging-host / provider / region>` |
| Config/secret checklist complete | `<yes/no + reference to owner record>` |
| T0–T9 results | `<case ID -> pass/fail + evidence link>` |
| Defects found / fixes / retests | `<IDs + status>` |
| Backup/restore evidence | `<backup/restore timestamp + scratch verification>` |
| Rollback evidence | `<previous/current IDs + result>` |
| Secret-leak check | `<scanner/result>` |
| Owner sign-off | `<name/date/decision>` |

## 4. Current status summary

| Area | Current status |
|---|---|
| T0 deployment/ingress | Not executed — staging host/DNS/TLS unavailable |
| T1 OAuth login/session/CSRF | Not executed — no staging OAuth App |
| T2 GitHub App installation/sync | Not executed — no staging GitHub App credentials |
| T3 webhooks | Not executed — no public HTTPS staging webhook endpoint/secret |
| T4 workflow/log retrieval + S3 | Not executed — no live GitHub installation or S3 bucket; no live log fetch |
| T5 Celery pipeline/recovery | Not executed on staging; CI E2E/isolated worker coverage only |
| T6 backup/restore/rollback | Not executed in this round; historical manual runbook drill exists but not on staging |
| T7 security/rate-limit/tenant checks | Automated tests pass; live staging checks not executed |
| T8 observability | App-level logs/metrics tested; live staging scrape/alert validation not executed |
| T9 cleanup | Not executed |
