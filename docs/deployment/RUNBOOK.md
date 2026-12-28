# Deployment runbook (Phase 17)

Day-2 operations for the single-host production-style Compose stack in
[README.md](README.md). All commands assume the repository root and a `0600`
`.env.production` file:

```bash
export CIFI_ENV=.env.production
export CIFI_COMPOSE="docker compose --env-file $CIFI_ENV -f docker-compose.prod.yml"
```

Never paste real secrets into shell history, tickets or logs. Prefer a secret
manager on the host; files should be mode `600`. The GitHub App PEM is a
separate host-only file (default `/etc/cifi/github_app.pem`) mounted read-only
through the `github_app_private_key` file-backed Compose secret at
`/run/secrets/github_app.pem`; it must stay outside the repository and image.
The backend services `migrate`, `api`, `worker` and `beat` run as uid/gid
`10001:10001` (from `backend/Dockerfile` `USER 10001:10001`; no Compose `user:`
override). Compose file-backed secrets are bind mounts and Compose ignores
`uid`, `gid` and `mode` for them, so host ownership/mode are authoritative.
On standard Linux rootful Docker without `userns-remap`, create `/etc/cifi`
(`root:root`, `0700`) and install the PEM owned by `10001:10001` with mode
`0400` (owner-read only; never world-readable). Under rootless Docker or
`userns-remap`, use the mapped host uid/gid (commonly subuid/subgid start +
`10001`; verify from daemon/namespace mapping) with mode `0400` and validate
with a temporary non-secret fixture before installing the real key.

Compose requires the host source file to exist at `up`; if the GitHub App is
intentionally disabled (`GITHUB_APP_ID` unset), a zero-byte empty non-secret
placeholder file owned by `10001:10001` with mode `0400` (mapped host uid/gid
for rootless/userns-remap) at that path is safe: the app does not read/parse it
when the App is disabled, and the placeholder does not validate a real GitHub
App integration. When enabled, use the real GitHub-generated PEM; missing,
unreadable, empty/whitespace or invalid PEM content fails startup validation
closed. Verify metadata only with
`sudo stat -c '%u:%g %a %n' /etc/cifi/github_app.pem` (expected
`10001:10001 400`); never print the key. The approved staging ingress is
host-installed Caddy with Let's Encrypt for a free DuckDNS hostname, proxying
to loopback `127.0.0.1:8080`; `RATE_LIMIT_TRUSTED_PROXY_HOPS=2` matches the
`Internet → Caddy → nginx → FastAPI` chain.

## 1. Deploy / update

```bash
# Review pending changes and run tests/CI first (CI runs on every push/PR;
# owner reports main branch protection requires the six checks and blocks
# force pushes/deletions as of 2026-12-27 — independent verification pending).
git pull --ff-only

# Take a database backup before schema changes (section 3).
$CIFI_COMPOSE build
$CIFI_COMPOSE up -d
$CIFI_COMPOSE ps
curl -fsS http://127.0.0.1:8080/health/ready
```

What happens:

- `migrate` runs `alembic upgrade head` as the owner role. If it fails, the API,
  worker and beat are not restarted (`service_completed_successfully`).
- `db-init` re-applies the idempotent runtime role/grant script after migrations
  so new tables also receive DML grants.
- `api`, `worker` and `beat` restart with the new image; `frontend` serves the
  new bundle only after the API is healthy.

**Migration safety:** apply additive/backwards-compatible migrations first,
deploy code, and remove old columns/tables in a later release. Downgrades can
lose data; restore from backup instead of running an untested downgrade.

## 2. Rollback

1. Stop traffic at the TLS proxy (for example stop/disable host Caddy or block
   ingress) or scale `frontend` to 0 if the API is broken.
2. Check out the previous known-good Git SHA (or pin image tags in a registry);
   rebuild/redeploy with `$CIFI_COMPOSE up -d --build`.
3. If a migration is not backwards compatible, restore the pre-deploy backup
   into a fresh database and point the runtime role at it (section 3), then
   restart `api`, `worker` and `beat`.
4. Verify `/health`, `/health/ready`, login, one read endpoint and worker logs.

## 3. Backup and restore (PostgreSQL)

Run backups as the database owner role. The commands below were exercised with a
plain-SQL dump and restore into a scratch database on 2026-12-26.

```bash
# Backup (write to an encrypted, off-host location in production)
umask 077
$CIFI_COMPOSE exec -T postgres pg_dump -U cifi -d cifi --no-owner > "cifi-$(date -u +%Y%m%dT%H%M%SZ).sql"

# Restore drill into a scratch database
$CIFI_COMPOSE exec -T postgres psql -U cifi -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE cifi_restore_check"
$CIFI_COMPOSE exec -T postgres psql -U cifi -d cifi_restore_check -v ON_ERROR_STOP=1 -q < cifi-YYYYMMDDTHHMMSSZ.sql
$CIFI_COMPOSE exec -T postgres psql -U cifi -d cifi_restore_check -At \
  -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'; SELECT version_num FROM alembic_version;"
$CIFI_COMPOSE exec -T postgres psql -U cifi -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE cifi_restore_check"

# Actual restore (destructive): stop writers first
$CIFI_COMPOSE stop api worker beat
$CIFI_COMPOSE exec -T postgres psql -U cifi -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE cifi"
$CIFI_COMPOSE exec -T postgres psql -U cifi -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE cifi OWNER cifi"
$CIFI_COMPOSE exec -T postgres psql -U cifi -d cifi -v ON_ERROR_STOP=1 -q < cifi-YYYYMMDDTHHMMSSZ.sql
$CIFI_COMPOSE up -d
```

Notes:

- Backups contain audit data and tenant/repository metadata: restrict access,
  encrypt at rest/in transit, and keep encrypted offsite copies (**Planned**
  automation).
- Dump does not include raw log artifacts in the `log_data` volume or the
  private Cloudflare R2 bucket. Back up the volume/bucket separately if
  point-in-time log recovery is required; R2 lifecycle/versioning is
  owner-managed and not configured by the application.
- `--no-owner` lets the restore run without the original owner roles; schema
  ownership remains with the restoring role (`cifi`), so re-run `db-init` after
  a restore to ensure runtime grants are present.

## 4. Redis loss / worker recovery

Redis is a broker and rate-limit store only; PostgreSQL is authoritative.

- Queue messages lost with Redis are not fatal for already-persisted runs:
  `investigation_jobs` rows remain. The Beat scheduler runs
  `recover_stale_investigations` and requeues jobs whose lease is stale
  (`INVESTIGATION_STALE_TIMEOUT_SECONDS`/`INVESTIGATION_REQUEUE_AFTER_SECONDS`).
- After recreating Redis, restart `worker` and `beat` so they reconnect, then
  check `$CIFI_COMPOSE logs --tail=100 worker beat`.
- In-flight work interrupted by a crash is retried up to
  `INVESTIGATION_MAX_ATTEMPTS`; after that the job is marked failed with a
  bounded error.
- Rate-limit counters reset on Redis loss (fail-open behaviour by design).

## 5. PostgreSQL outage

- Liveness `/health` stays `200`; readiness `/health/ready` returns `503` and the
  frontend proxy still serves the SPA. API requests that need the database fail
  with the standard error envelope; no internal details are returned.
- Start PostgreSQL, wait for `healthy`, then confirm `/health/ready` is `200`.
  Connections use `pool_pre_ping`; check API logs for connection errors.
- Do not run migrations during an outage.

## 6. Secret rotation

| Secret | Procedure |
|---|---|
| `POSTGRES_PASSWORD` | Change in PostgreSQL (`ALTER ROLE cifi PASSWORD ...`), update `.env.production`, `docker compose up -d` to recreate `postgres`, `migrate`, `db-init`, `api`, `worker`, `beat`. |
| `APP_DB_PASSWORD` | Update `.env.production`, re-run `db-init` (it executes `ALTER ROLE`), then recreate `api`, `worker`, `beat`. |
| `REDIS_PASSWORD` | Update `.env.production`, recreate `redis` (requires restart; broker messages are transient), then `api`, `worker`, `beat`. |
| `SECRET_KEY` | **Rotating invalidates existing sessions, CSRF tokens, encrypted GitHub OAuth tokens and derived encryption keys.** Announce logout, update `.env.production`, recreate API/worker/beat; users must sign in again and re-link GitHub where required. |
| `GITHUB_OAUTH_CLIENT_SECRET` / `GITHUB_WEBHOOK_SECRET` | Rotate in GitHub settings first, update `.env.production`, recreate `api`/`worker`/`beat`. For webhook secret, keep the old secret only as long as GitHub delivery retries require. |
| GitHub App private key | Rotate in GitHub App settings first, install the replacement host PEM at `/etc/cifi/github_app.pem` owned by `10001:10001` with mode `0400` on standard Linux rootful Docker (mapped host uid/gid under rootless/userns-remap; Compose ignores file-secret `uid`/`gid`/`mode`), then recreate `migrate`/`api`/`worker`/`beat` so Compose re-creates the read-only secret mount. Verify metadata only (`sudo stat -c '%u:%g %a %n' /etc/cifi/github_app.pem`); do not print the key or commit it. |
| `METRICS_BEARER_TOKEN` | Generate a new token, update scraper config and `.env.production`, restart `api`. Keep `/metrics` private. |

Restart only affected services (`$CIFI_COMPOSE up -d api worker beat`).

## 7. Logs and metrics

```bash
$CIFI_COMPOSE logs -f --tail=200 api
$CIFI_COMPOSE logs -f --tail=200 worker
$CIFI_COMPOSE logs -f --tail=200 beat
$CIFI_COMPOSE logs --tail=200 frontend
```

Production API/worker logs are one JSON object per line with a `request_id`
correlated across HTTP requests and Celery tasks. Logs redact/bound fields and
secret shapes but still depend on host log rotation; centralized shipping and
retention are **Planned**.

Metrics (when `METRICS_ENABLED=true` and `METRICS_BEARER_TOKEN` is set):

- Scrape `/metrics` directly from `api:8000` on the internal network; frontend
  nginx returns `404` for `/metrics` and Caddy (the public ingress) denies it.
- Useful series: `cifi_http_requests_total`, `cifi_http_request_duration_seconds`,
  `cifi_http_requests_in_flight`, `cifi_rate_limit_rejections_total`,
  `cifi_readiness_checks_total`, `cifi_webhook_events_total`,
  `cifi_investigations_total`, `cifi_logs_purged_total`.
- Metrics are per process and reset on restart. Worker metrics are not exposed
  over HTTP yet; rely on correlated worker logs until that is implemented.

## 8. Log storage and retention

- Local mode uses the `log_data` volume mounted at `/var/lib/cifi/logs` in both
  `api` and `worker`. It is writable only by uid `10001`. This works on a single
  host; for multiple hosts use `LOG_STORAGE_BACKEND=s3` or a shared volume with
  appropriate ownership.
- The approved staging profile uses a private Cloudflare R2 bucket with
  `LOG_STORAGE_BACKEND=s3`, `LOG_S3_REGION=auto`,
  `LOG_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com`,
  `LOG_S3_SERVER_SIDE_ENCRYPTION=false` (R2 encrypts at rest automatically and
  does not implement the SSE-S3 request header),
  `AWS_REQUEST_CHECKSUM_CALCULATION=when_required` and
  `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required` (R2 does not support
  full-object CRC-32 checksums). Live R2 save/read/delete/purge verification is
  still required; see [S3_STORAGE_SETUP.md](../production/S3_STORAGE_SETUP.md).
- Expired-log purge runs from Celery Beat (`LOG_PURGE_INTERVAL_MINUTES`) and
  removes stored artifacts whose expiry passed, bounded per batch. Monitor
  `cifi_logs_purged_total` and worker logs.
- `workflow_logs` metadata and investigation reports/evidence follow database
  backup/retention; evidence excerpts are bounded redacted text. Audit-log
  retention/purge is not automated yet (see Phase 15/17 gaps).

## 9. Worker scaling

```bash
# Scale workers on the single host (Beat must remain exactly one instance)
$CIFI_COMPOSE up -d --scale worker=2
```

Workers share the default `investigations` queue (configurable via
`CELERY_TASK_QUEUE`) and PostgreSQL row locking makes claims idempotent. Do
not scale `beat` above one; duplicate schedulers would duplicate recurring
tasks. `migrate`/`db-init` remain one-shot. For multi-host, move to S3 log
storage and an external/managed Redis/PostgreSQL.

## 10. Common health checks

```bash
$CIFI_COMPOSE ps
curl -sS -i http://127.0.0.1:8080/health
curl -sS -i http://127.0.0.1:8080/health/ready
curl -sS -i http://127.0.0.1:8080/api/v1/auth/me   # expect 401 envelope when signed out
$CIFI_COMPOSE exec -T api id                       # expect uid=10001(cifi) gid=10001(cifi)
$CIFI_COMPOSE exec -T worker celery -A app.orchestration.celery_app:celery_app inspect ping
$CIFI_COMPOSE exec -T api stat -c '%u:%g %a %n' /run/secrets/github_app.pem  # metadata only; expected 10001:10001 400
$CIFI_COMPOSE exec -T api python -c "import os; print('pem_readable=', os.access('/run/secrets/github_app.pem', os.R_OK))"  # never print key contents
```

If the API is unhealthy: inspect `api` logs; check `postgres`/`redis` health;
verify `migrate`/`db-init` exited 0 (`$CIFI_COMPOSE ps -a`). If the frontend is
unhealthy: check nginx logs and confirm CSP/headers with
`curl -sSI http://127.0.0.1:8080/`. For the approved staging ingress, also check
`systemctl status caddy`, `journalctl -u caddy --tail=100`, and public HTTPS
health/headers at `https://<staging-subdomain>.duckdns.org/health/ready`
(placeholder hostname; no live host exists in this repository environment).

## 11. Incident checklist

1. Preserve evidence: copy `$CIFI_COMPOSE logs` and relevant metrics before
   restarting or pruning.
2. Rotate exposed credentials (`SECRET_KEY` invalidates sessions/tokens; rotate
   GitHub secrets and DB/Redis passwords). Remove compromised host access.
3. If a tenant boundary or auth bypass is suspected, disable the affected
   GitHub App/OAuth app and inspect `audit_logs` via the admin endpoint or SQL
   as owner.
4. Restore from a verified backup if data integrity is in doubt; run restore
   drill into a scratch database first.
5. Record the timeline and follow-up fixes in the changelog/security docs.
