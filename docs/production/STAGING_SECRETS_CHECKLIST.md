# Staging Secrets and Configuration Checklist

**Status:** **CONFIGURATION REQUIRED** (owner-controlled values) —
owner decisions are finalized: ₹0/month, no purchased domain, public portfolio
demonstration, synthetic test data only, Oracle Cloud Always Free Ampere A1
ARM64 2 OCPU/12 GB target (subject to eligibility/capacity), private Cloudflare
R2 bucket, free DuckDNS hostname, host-installed Caddy + Let's Encrypt, and the
existing Docker Compose architecture. Configuration for the PEM Compose secret,
proxy hops and R2 settings is implemented locally (uncommitted pending review).
No staging or production secret values exist in this repository, and no real
values were read, printed, generated or requested while preparing this
checklist.

This checklist is a placeholder template. Do not commit filled-in values, do
not paste values into chat or tickets, and do not reuse local development
secrets. Store staging values in the owner's secret store or a `0600`
`.env.production` on the approved host, and the GitHub App PEM in a separate
host-only file (`GITHUB_APP_PRIVATE_KEY_FILE`, default
`/etc/cifi/github_app.pem`). On standard Linux rootful Docker (no
`userns-remap`), install it owned by `10001:10001` with mode `0400` (the
backend container runtime uid/gid); under rootless Docker or `userns-remap`
use the mapped host uid/gid. The local `.env` is development-only and
git-ignored; it was not read or printed in this round.

Related: [STAGING_DECISION.md](STAGING_DECISION.md),
[GITHUB_APP_SETUP.md](GITHUB_APP_SETUP.md),
[S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md),
[docs/deployment/README.md](../deployment/README.md),
[docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md).

## 1. Ground rules

- Never print `docker compose config` output where secrets could appear; run
  `... config >/dev/null` only to validate syntax and exit status.
- `.env.production` is git-ignored by `.env.*` in `.gitignore`; confirm with
  `git check-ignore -v .env.production` before creating it. Both Docker build
  contexts exclude `.env*` via `.dockerignore`.
- Mode `600`, owner-only, on the approved host. Do not email/screenshot it.
- Use only staging credentials from a dedicated test GitHub account/org,
  staging OAuth App, staging GitHub App and non-production bucket.
- Generate secrets with `openssl rand -hex 32` (or the lengths below) into the
  owner's environment; never hardcode them in commands copied to shell history,
  scripts, CI or documentation. The values below are placeholders only.
- Production Compose (`docker-compose.prod.yml`) hard-codes
  `ENVIRONMENT=production` for `migrate`, `api`, `worker`, `beat`; staging on
  this reference topology runs with production validation and secure cookie /
  HSTS / JSON-log behavior. Do not weaken those settings to make staging pass.
- Production Compose mounts the host GitHub App PEM read-only via the
  `github_app_private_key` secret at `/run/secrets/github_app.pem` for
  `migrate`/`api`/`worker`/`beat`, with container path set by
  `GITHUB_APP_PRIVATE_KEY_PATH`. The host source path is
  `GITHUB_APP_PRIVATE_KEY_FILE` (default `/etc/cifi/github_app.pem`, outside
  the repository). All four services run as uid/gid `10001:10001` (from
  `backend/Dockerfile` `USER 10001:10001`, no Compose `user:` override).
  File-backed Compose secrets are bind mounts: Compose ignores `uid`, `gid`
  and `mode` for them, so those attributes are omitted from
  `docker-compose.prod.yml` and host ownership/mode are authoritative.
  - Standard Linux rootful Docker without `userns-remap`:
    create the directory with `sudo install -d -o root -g root -m 0700 /etc/cifi`;
    install the real PEM when the App is enabled with
    `sudo install -o 10001 -g 10001 -m 0400 /secure/path/github-app.pem /etc/cifi/github_app.pem`
    (then remove the source file), or with
    `sudo install -o 10001 -g 10001 -m 0400 /dev/null /etc/cifi/github_app.pem`
    for an intentionally disabled App. Never print the key; verify only
    metadata with `sudo stat -c '%u:%g %a %n' /etc/cifi/github_app.pem`
    (expected `10001:10001 400`). Never use world-readable mode for a real key.
  - Rootless Docker or `userns-remap` maps `10001:10001` to a mapped host
    uid/gid (commonly subuid/subgid start + `10001`); determine the mapping
    from the daemon config/`uid_map`/`gid_map`, own the file by that mapped
    uid/gid with mode `0400`, ensure directory traversal, and validate with a
    temporary non-secret fixture before installing the real PEM.
- Compose requires the file to exist when creating containers even when GitHub
  App credentials are intentionally unused; `docker compose config` still
  validates without it. If the App is intentionally disabled (`GITHUB_APP_ID`
  unset), a zero-byte empty non-secret host placeholder file owned by
  `10001:10001` with mode `0400` (mapped uid/gid for rootless/userns-remap) is
  safe because the application does not read/parse the PEM path when
  `GITHUB_APP_ID` is unset (`migrate` shares the same validation). The
  placeholder does not validate a real GitHub App integration. If enabling the
  App, provide the real GitHub-generated PEM; missing, unreadable,
  empty/whitespace-only or invalid PEM content fails startup validation
  closed. Never commit key material or generate key-like placeholders in the
  repo. Inline `GITHUB_APP_PRIVATE_KEY` remains an alternative for
  non-Compose runs; see [GITHUB_APP_SETUP.md](GITHUB_APP_SETUP.md).
- Approved ingress: host-installed Caddy on public ports 80/443 obtains Let's
  Encrypt certificates for the free DuckDNS hostname
  `https://<staging-subdomain>.duckdns.org` (placeholder, not created) and
  proxies to loopback `127.0.0.1:8080`; `RATE_LIMIT_TRUSTED_PROXY_HOPS=2`
  matches `Internet → Caddy → nginx → FastAPI`. Never expose PostgreSQL, Redis,
  API, metrics or host port 8080 publicly.

## 2. Required variables

Every row is unchecked until the owner provisions and verifies it.

### Core runtime / database / broker

| Variable | Required | Placeholder / format | Validation / notes | Done |
|---|---|---|---|---|
| `ENVIRONMENT` | Yes | Compose injects `production` | Validated enum; Compose overrides env_file for app services; production rules apply | [ ] |
| `POSTGRES_DB` | Yes (default `cifi`) | `cifi` or staging DB name | Used by postgres/migrate/db-init | [ ] |
| `POSTGRES_USER` | Yes (default `cifi`) | `cifi` | Database owner/migration role; not used by API/worker/beat | [ ] |
| `POSTGRES_PASSWORD` | Yes | `<random-owner-db-password>` (`openssl rand -hex 24`) | Required by Compose; used only by postgres, migrate, db-init; blanked for app services | [ ] |
| `APP_DB_USER` | Yes (default `cifi_app`) | `cifi_app` | Least-privilege runtime role created by db-init | [ ] |
| `APP_DB_PASSWORD` | Yes | `<random-runtime-db-password>` (`openssl rand -hex 24`) | Required by Compose; used for API/worker/beat `DATABASE_URL`; never owner password | [ ] |
| `REDIS_PASSWORD` | Yes | `<random-redis-password>` (`openssl rand -hex 16`) | Required by Compose; broker + rate-limit counters; no URL-reserved chars if using hex | [ ] |
| `DATABASE_URL` | Generated by Compose for containers; required locally | `postgresql+psycopg://<user>:<password>@postgres:5432/<db>` | Compose builds runtime URL from APP_DB_USER/PASSWORD; no manual localhost URL in production env_file unless overriding intentionally | [ ] |
| `REDIS_URL` | Generated by Compose for containers; required locally | `redis://:<password>@redis:6379/0` | Compose builds from REDIS_PASSWORD; must be `redis://` or `rediss://`; schema validated at startup | [ ] |
| `SECRET_KEY` | Yes | `<at-least-32-random-chars>` (`openssl rand -hex 32`) | Required in production/OAuth; >=32 chars; used for CSRF, encryption key derivation, rate-limit key hashing. Changing it invalidates sessions/CSRF/encrypted OAuth tokens | [ ] |
| `ORCHESTRATION_BACKEND` | Yes | `celery` | Compose injects `celery`; production rejects inline/eager | [ ] |
| `CELERY_TASK_ALWAYS_EAGER` | Yes | `false` | Production rejects `true`; range/default validation | [ ] |
| `CELERY_TASK_QUEUE` | Optional (default `investigations`) | `investigations` | Regex `[a-z0-9][a-z0-9_-]{0,63}` | [ ] |
| `CELERY_WORKER_CONCURRENCY` | Optional (default 2) | `2` | Compose worker command only | [ ] |
| `LOG_LEVEL` | Optional (default `INFO`) | `INFO` | Validated enum | [ ] |
| `DEBUG` | Yes | `false` | Production rejects `true` | [ ] |
| `DB_ECHO` | Optional (default `false`) | `false` | Keep false in staging; avoid SQL logs | [ ] |

### Staging origin, CORS, proxy and rate limiting

| Variable | Required | Placeholder / format | Validation / notes | Done |
|---|---|---|---|---|
| `FRONTEND_URL` | Yes | `https://<staging-subdomain>.duckdns.org` | Must start `http://` or `https://`; OAuth + install callbacks redirect here; use the HTTPS DuckDNS staging origin | [ ] |
| `GITHUB_OAUTH_REDIRECT_URI` | Yes | `https://<staging-subdomain>.duckdns.org/api/v1/auth/github/callback` | Must match GitHub OAuth App callback exactly | [ ] |
| `CORS_ALLOW_ORIGINS` | Yes | `[]` | Same-origin nginx deployment; wildcard rejected; JSON list required if cross-origin API | [ ] |
| `RATE_LIMIT_ENABLED` | Yes | `true` | Production rejects `false`; Compose injects `true` | [ ] |
| `RATE_LIMIT_TRUSTED_PROXY_HOPS` | Yes | `2` | Production Compose injects `2` for the approved `Internet → Caddy → nginx → FastAPI` chain; both Caddy and nginx append `X-Forwarded-For`. Change only if the ingress chain changes; wrong value weakens/breaks keying and client attribution | [ ] |
| `RATE_LIMIT_WINDOW_SECONDS` | Optional (default 60) | `60` | Bounds 1..3600 | [ ] |
| `RATE_LIMIT_AUTH_REQUESTS` | Optional (default 30) | `30` | Per-IP fixed window; tune only with owner approval | [ ] |
| `RATE_LIMIT_MUTATION_REQUESTS` | Optional (default 120) | `120` | Mutating API requests | [ ] |
| `RATE_LIMIT_READ_REQUESTS` | Optional (default 600) | `600` | Read API requests | [ ] |
| `RATE_LIMIT_WEBHOOK_REQUESTS` | Optional (default 120) | `120` | GitHub webhook endpoint | [ ] |
| `RATE_LIMIT_KEY_PREFIX` | Optional (default `cifi:ratelimit`) | `cifi:staging:ratelimit` if isolating staging keys | Regex `[a-z0-9][a-z0-9:_-]{0,63}` | [ ] |
| `MAX_REQUEST_BODY_BYTES` | Optional (default 1000000) | `1000000` | Must stay aligned with `client_max_body_size 1m` in `frontend/nginx.conf` | [ ] |
| `DOCS_ENABLED` | Yes (explicit) | `false` | Production defaults off; keep `/docs`, `/redoc`, `/openapi.json` disabled unless owner approves exposure | [ ] |

### GitHub OAuth App (login)

| Variable | Required | Placeholder / format | Validation / notes | Done |
|---|---|---|---|---|
| `GITHUB_OAUTH_CLIENT_ID` | Yes for live login | `<staging-oauth-client-id>` | Must be paired with client secret; missing pair -> 503 login endpoints | [ ] |
| `GITHUB_OAUTH_CLIENT_SECRET` | Yes for live login | `<staging-oauth-client-secret>` | SecretStr; never log/print; rotate on exposure | [ ] |
| `GITHUB_OAUTH_REDIRECT_URI` | Yes | `https://<staging-subdomain>.duckdns.org/api/v1/auth/github/callback` | Matches OAuth App callback; scheme validation | [ ] |
| `SESSION_TTL_SECONDS` | Optional (default 28800) | `28800` | 300..2592000 seconds | [ ] |
| `SESSION_COOKIE_SECURE` | Leave unset (defaults true in production) | `true` if explicit | Do not disable on HTTPS staging | [ ] |
| `OAUTH_STATE_TTL_SECONDS` | Optional (default 600) | `600` | 60..3600 | [ ] |

### GitHub App and webhooks

| Variable | Required | Placeholder / format | Validation / notes | Done |
|---|---|---|---|---|
| `GITHUB_APP_ID` | Yes for App flows | `<numeric-app-id>` | Setting it without a readable private key fails startup validation | [ ] |
| `GITHUB_APP_SLUG` | Yes for install URL | `<app-slug>` | Used to build `https://github.com/apps/<slug>/installations/new` | [ ] |
| `GITHUB_APP_PRIVATE_KEY_FILE` | Host-only (Compose interpolation) | `/etc/cifi/github_app.pem` | Host path mounted read-only as the `github_app_private_key` Compose secret (file-backed bind mount; Compose ignores `uid`/`gid`/`mode`). Standard Linux rootful Docker: directory `/etc/cifi` root:root `0700`; file owned `10001:10001`, mode `0400` (rootless/userns-remap: mapped host uid/gid, mode `0400`). Keep outside repo; file must exist at `up` even if App unused (zero-byte empty placeholder owned `10001:10001` mode `0400` safe only when `GITHUB_APP_ID` unset; placeholder does not validate a real App integration; real GitHub-generated PEM when enabled); never commit/print key material | [ ] |
| `GITHUB_APP_PRIVATE_KEY_PATH` | Yes when using PEM mount | `/run/secrets/github_app.pem` | Production Compose sets this container path and mounts the secret read-only in `migrate`/`api`/`worker`/`beat`; must match secret target; not read/parsed when `GITHUB_APP_ID` unset; missing/unreadable/empty/invalid PEM content fails startup validation closed when `GITHUB_APP_ID` set | [ ] |
| `GITHUB_APP_PRIVATE_KEY` | Alternative to path (non-Compose) | `<pem-or-placeholder>` | Inline secret; verify env-file/newline handling with a temporary non-secret test value first (not a real/fake private key); never commit/print; leave unset when using mounted PEM | [ ] |
| `GITHUB_WEBHOOK_SECRET` | Yes in production with App | `<random-webhook-secret>` | Required when App configured in production; endpoint fails closed 503 if unset; never log/print | [ ] |
| `GITHUB_API_BASE_URL` | Optional (default `https://api.github.com`) | `https://api.github.com` | Must be HTTPS (loopback HTTP only for tests) | [ ] |
| `GITHUB_MAX_RETRIES` | Optional (default 3) | `3` | 0..6 | [ ] |
| `GITHUB_TIMEOUT_SECONDS` | Optional (default 10) | `10` | 1..60 seconds | [ ] |
| `GITHUB_TOKEN_REFRESH_MARGIN_SECONDS` | Optional (default 300) | `300` | 0..1800 seconds | [ ] |
| `GITHUB_INSTALL_STATE_TTL_SECONDS` | Optional (default 600) | `600` | 60..3600 seconds | [ ] |
| `WEBHOOK_MAX_BODY_BYTES` | Optional (default 1000000) | `1000000` | 1024..10000000; align with nginx body cap | [ ] |

### Log storage, redaction and retention

| Variable | Required | Placeholder / format | Validation / notes | Done |
|---|---|---|---|---|
| `LOG_STORAGE_BACKEND` | Yes | `s3` (owner-approved staging profile: private Cloudflare R2 bucket) | `s3` requires bucket; image includes `s3` extra; `local` remains the app/default for development and non-staging use | [ ] |
| `LOG_STORAGE_LOCAL_ROOT` | Yes in Compose | `/var/lib/cifi/logs` | Shared `log_data` volume for api/worker on single host; writable by uid 10001; unused for log bodies when `s3` is active | [ ] |
| `LOG_MAX_BYTES` | Optional (default 20000000) | `20000000` | Bounded fetch/storage limits | [ ] |
| `LOG_MAX_LINES` | Optional (default 200000) | `200000` | Bounds | [ ] |
| `LOG_PARSE_MAX_LINE_CHARS` | Optional (default 16384) | `16384` | Bounds | [ ] |
| `LOG_RESPONSE_MAX_BYTES` | Optional (default 1000000) | `1000000` | API response cap | [ ] |
| `LOG_RETENTION_DAYS` | Yes/owner policy | `30` default | 1..3650; expiry metadata controls Beat purge | [ ] |
| `LOG_FETCH_MAX_JOBS_PER_RUN` | Optional (default 10) | `10` | 1..100 | [ ] |
| `LOG_SYNC_MAX_RUNS` | Optional (default 20) | `20` | 1..100 | [ ] |
| `LOG_S3_BUCKET` | Yes if s3 | `<staging-logs-bucket>` | Required for s3; R2 bucket must be private (no `r2.dev` public access/public custom domain) | [ ] |
| `LOG_S3_PREFIX` | Optional (default `logs`) | `logs/staging` if isolated | Prefix validated as storage key; keep environment-isolated | [ ] |
| `LOG_S3_REGION` | Yes for AWS; R2 profile | `auto` for R2; `<region>` for AWS S3 | Passed to boto3 if set; R2 uses `auto` | [ ] |
| `LOG_S3_ENDPOINT_URL` | Yes for R2/MinIO | `https://<account-id>.r2.cloudflarestorage.com` | Must start `https://` (loopback HTTP only for local object storage); use jurisdiction endpoint only for a jurisdiction-specific bucket | [ ] |
| `LOG_S3_ACCESS_KEY_ID` | Yes for R2 API token | `<r2-access-key-id>` | R2 S3 API token scoped to the staging bucket with Object Read & Write; paired with secret | [ ] |
| `LOG_S3_SECRET_ACCESS_KEY` | Yes for R2 API token | `<r2-secret-access-key>` | SecretStr; paired with access key; never print/commit | [ ] |
| `LOG_S3_USE_SSL` | Optional (default true) | `true` | Keep true; loopback TLS exception only if owner approves local MinIO | [ ] |
| `LOG_S3_SERVER_SIDE_ENCRYPTION` | Optional (app default true) | `false` for R2; `true` for AWS S3/MinIO | R2 does not implement the SSE-S3 PutObject header and encrypts objects at rest automatically with AES-256; keep default `true` for AWS S3/MinIO. KMS CMK not implemented without code change | [ ] |
| `AWS_REQUEST_CHECKSUM_CALCULATION` | R2 profile | `when_required` | Compose default `when_supported` preserves AWS S3/MinIO behavior; R2 does not support full-object CRC-32 checksums | [ ] |
| `AWS_RESPONSE_CHECKSUM_VALIDATION` | R2 profile | `when_required` | Compose default `when_supported` preserves AWS S3/MinIO behavior; required for pinned botocore with R2 | [ ] |

### Mitigation, orchestration and log purge tuning

| Variable | Required | Placeholder / default | Notes | Done |
|---|---|---|---|---|
| `INVESTIGATION_MAX_ATTEMPTS` | Optional (3) | `3` | 1..10; retries bounded | [ ] |
| `INVESTIGATION_RETRY_BASE_SECONDS` | Optional (15) | `15` | Must not exceed max | [ ] |
| `INVESTIGATION_RETRY_MAX_SECONDS` | Optional (300) | `300` | Bounded 1..86400 | [ ] |
| `INVESTIGATION_TASK_SOFT_TIME_LIMIT_SECONDS` | Optional (120) | `120` | Must be < hard limit | [ ] |
| `INVESTIGATION_TASK_TIME_LIMIT_SECONDS` | Optional (180) | `180` | Bounded | [ ] |
| `INVESTIGATION_REQUEUE_AFTER_SECONDS` | Optional (600) | `600` | Recovery threshold | [ ] |
| `INVESTIGATION_STALE_TIMEOUT_SECONDS` | Optional (900) | `900` | Must exceed hard limit | [ ] |
| `INVESTIGATION_RECOVERY_INTERVAL_SECONDS` | Optional (120) | `120` | Beat schedule interval | [ ] |
| `LOG_PURGE_INTERVAL_MINUTES` | Optional (60) | `60` | Beat schedule | [ ] |
| `LOG_PURGE_BATCH_SIZE` | Optional (100) | `100` | 1..1000 | [ ] |
| `LOG_PURGE_MAX_BATCHES` | Optional (10) | `10` | 1..100 | [ ] |
| `FRONTEND_PORT` | Optional (8080) | `8080` | Loopback host port for external TLS proxy; keep bound to 127.0.0.1 | [ ] |

### Observability (optional; disabled by default in production)

| Variable | Required | Placeholder / format | Validation / notes | Done |
|---|---|---|---|---|
| `METRICS_ENABLED` | Yes explicit | `false` baseline; `true` only if scraping approved | Production defaults disabled; Compose default false | [ ] |
| `METRICS_BEARER_TOKEN` | Required if `METRICS_ENABLED=true` | `<random-token>` (`openssl rand -hex 32`) | 16-256 chars of `[A-Za-z0-9._~+/=-]`; required in production when enabled; never put in URL/logs; rotate + restart API | [ ] |
| `APP_ENV_FILE` | Optional (default `.env.production`) | `/path/to/owner/.env.production` | Compose env_file path override; keep file mode 600 | [ ] |

`TEST_DATABASE_URL` is test-only and must not be set for staging runtime.

## 3. Validation and verification steps (owner/operator, after values exist)

Do not print secret values while running these.

```bash
# 1. Confirm production env file is ignored and mode is 600; check PEM metadata only
git check-ignore -v .env.production
stat -c '%a %n' .env.production 2>/dev/null || stat -f '%Lp %N' .env.production
# Standard Linux rootful Docker (no userns-remap): expected 10001:10001 400.
# For rootless/userns-remap, expected mapped_host_uid:mapped_host_gid 400.
sudo stat -c '%u:%g %a %n' /etc/cifi/github_app.pem
sudo namei -l /etc/cifi/github_app.pem   # metadata only; never print key contents

# 2. Create secure host directory and install the PEM without printing it
# (choose exactly one of the two install commands below; source is outside repo)
sudo install -d -o root -g root -m 0700 /etc/cifi
# If GitHub App enabled (real GitHub-generated PEM; then remove source):
sudo install -o 10001 -g 10001 -m 0400 /secure/path/github-app.pem /etc/cifi/github_app.pem
rm -f /secure/path/github-app.pem
# OR if GitHub App intentionally disabled (GITHUB_APP_ID unset):
# sudo install -o 10001 -g 10001 -m 0400 /dev/null /etc/cifi/github_app.pem

# 3. Validate Compose interpolation/config without displaying values
docker compose --env-file .env.production -f docker-compose.prod.yml config >/dev/null

# 4. Build/up after owner approval (values never passed as CLI args)
# Note: docker compose up/create requires GITHUB_APP_PRIVATE_KEY_FILE (default
# /etc/cifi/github_app.pem) to exist even when GitHub App credentials are unused.
# If the App is intentionally disabled, a zero-byte empty placeholder file at
# that path (owned by 10001:10001, mode 0400, outside repo) is safe; the app
# never reads it when GITHUB_APP_ID is unset, and it does not validate a real
# GitHub App integration. When enabled, use the real GitHub-generated PEM.
docker compose --env-file .env.production -f docker-compose.prod.yml build
docker compose --env-file .env.production -f docker-compose.prod.yml up -d

# 5. Verify container metadata/readability only (never cat/print the key)
docker compose --env-file .env.production -f docker-compose.prod.yml exec -T api \
  stat -c '%u:%g %a %n' /run/secrets/github_app.pem
docker compose --env-file .env.production -f docker-compose.prod.yml exec -T api \
  python -c "import os; print('readable=', os.access('/run/secrets/github_app.pem', os.R_OK))"

# 4. Verify containers start (startup validation fails closed on weak/missing values)
docker compose --env-file .env.production -f docker-compose.prod.yml ps -a
```

Then run the checklist in [STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md):

- No secret appears in `docker compose logs`, container environment dumps,
  process listings, image layers, `git status`/tracked files, CI logs or
  screenshots.
- API/worker/beat start cleanly with production validation; migrate/db-init
  exit 0; `/health/ready` returns 200; login/CSRF/session cookies work;
  OAuth/App/webhook flows pass; S3 path (if chosen) saves/reads/deletes and
  purges; `SECRET_KEY` rotation behavior is understood and tested on staging.
- With the mounted PEM, verify the container sees the same read-only file at
  `/run/secrets/github_app.pem` (for example compare metadata/permissions only,
  never print the key) and that App JWT signing succeeds after `GITHUB_APP_ID`
  is configured; without GitHub App credentials, verify startup still succeeds
  with the empty placeholder file present but `GITHUB_APP_ID` unset (and that
  installation endpoints remain disabled with 503 `github_app_not_configured`).
- Confirm Caddy serves HTTPS for `https://<staging-subdomain>.duckdns.org`,
  redirects HTTP to HTTPS, denies `/metrics`, and that only ports 80/443 are
  publicly reachable (SSH restricted to owner IP).
- Confirm R2 put/get/delete/purge behavior with the real private bucket; until
  executed, R2 remains **IMPLEMENTED — LIVE VERIFICATION PENDING**.

## 4. Rotation and incident reminders

| Secret | Rotation effect / procedure |
|---|---|
| `POSTGRES_PASSWORD` | Update role password in PostgreSQL and env file, recreate postgres/migrate/db-init/api/worker/beat |
| `APP_DB_PASSWORD` | Update env, re-run `db-init` (`ALTER ROLE`), recreate api/worker/beat |
| `REDIS_PASSWORD` | Update env, recreate redis then api/worker/beat; broker messages transient, durable jobs remain in PostgreSQL |
| `SECRET_KEY` | Invalidates sessions, CSRF tokens and encrypted GitHub OAuth tokens; announce logout, rotate, recreate API/worker/beat, users re-login/re-link |
| `GITHUB_OAUTH_CLIENT_SECRET` / `GITHUB_WEBHOOK_SECRET` | Rotate in GitHub first where applicable, update env/secret file, recreate affected services; never commit old values |
| GitHub App private key | Rotate in GitHub App settings first, replace host PEM at `GITHUB_APP_PRIVATE_KEY_FILE` (default `/etc/cifi/github_app.pem`, owned by `10001:10001` with mode `0400` on standard Linux rootful Docker or mapped host uid/gid under rootless/userns-remap, outside repo), recreate `migrate`/`api`/`worker`/`beat`; verify metadata only; never print/commit old or new key |
| R2 / S3 access keys | Rotate in Cloudflare R2/IAM, update env/secret store, recreate api/worker; verify save/read/purge; never print keys |
| `METRICS_BEARER_TOKEN` | Generate new token, update scraper and env, restart API; keep `/metrics` internal |

If a secret is exposed: stop exposure path, rotate immediately, inspect audit
logs/logs (redacted) for abuse, follow [docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md)
incident checklist, and record the incident without copying secret values into
the record. See also [BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md)
for securing `SECRET_KEY` in disaster recovery (restoring the DB without the
original `SECRET_KEY` loses encrypted OAuth tokens).

## 5. Current checklist status

**Owner decisions approved; configuration implemented; values not
provisioned:** no Oracle host, DuckDNS hostname, Caddy certificate, GitHub
OAuth/App credentials, webhook secret, PEM file, R2 bucket/token or
`.env.production` exists in this repository environment, so all value
checkboxes above remain unchecked. The approved Compose/doc/test changes remain
uncommitted pending owner review. This checklist is documentation only and does
not modify secrets, infrastructure or repository settings.
