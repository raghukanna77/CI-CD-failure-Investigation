# Deployment guide (Phase 17)

Production-style single-host deployment for CI Failure Investigator using
Docker Compose. This is a reference topology for a small deployment; no public
host, DNS name or TLS certificate was provisioned or tested in this development
environment. Multi-host orchestration (Kubernetes/ECS), autoscaling and managed
PostgreSQL/Redis are out of scope and remain **Planned**.

Operational procedures (updates, rollback, backup/restore, secret rotation,
incident response) are in [RUNBOOK.md](RUNBOOK.md).

## Topology

```
Internet
   │ HTTPS (TLS terminates at your reverse proxy / ingress / load balancer)
   ▼
TLS proxy :443  ── loopback :8080 ──> frontend (nginx-unprivileged, uid 101)
                                         ├── static SPA + restrictive CSP/security headers
                                         ├── /api/      -> http://api:8000
                                         ├── /health    -> http://api:8000
                                         ├── /health/ready -> http://api:8000
                                         └── /metrics   -> 404 (always blocked here)
                                                │
                                                ▼
                                  api (uvicorn, uid 10001) ──> postgres:5432 (internal network only)
                                                │            └──> redis:6379 (internal network only)
                                                ├──> GitHub API / OAuth / webhook (outbound HTTPS)
                                                └──> log_data volume (or S3-compatible storage)
worker (Celery, uid 10001) ──> postgres, redis, log_data, GitHub API
beat   (Celery beat, uid 10001, single instance) ──> postgres, redis
migrate (one-shot, DB owner) ──> alembic upgrade head
db-init (one-shot, psql as postgres superuser) ──> least-privilege cifi_app role + grants
```

Only the frontend port is published, and it is bound to `127.0.0.1` by default.
PostgreSQL and Redis publish no host ports. The API is only reachable from the
`edge`/`backend` Docker networks.

## Assets

| File | Purpose |
|---|---|
| `backend/Dockerfile` | Multi-stage image for API, worker, beat and migrations. `uv sync --frozen --no-dev --extra s3` from `uv.lock`; runtime is `python:3.13-slim-bookworm`, non-root uid `10001`, no build tools, runnable with a read-only root filesystem. |
| `frontend/Dockerfile` | Builds the Vite SPA with `node:24-alpine` (`npm ci`) and serves `dist/` with `nginxinc/nginx-unprivileged:1.27-alpine` (uid `101`, port `8080`). |
| `frontend/nginx.conf` | Static SPA fallback, same-origin `/api` and `/health` reverse proxy, CSP and security headers, `/metrics` denial, upload cap `1m`. |
| `docker-compose.prod.yml` | Production-style stack: `postgres`, `redis`, `migrate`, `db-init`, `api`, `worker`, `beat`, `frontend`. App containers use `read_only: true`, `tmpfs: [/tmp]`, `cap_drop: [ALL]` and `no-new-privileges:true`; no Docker socket or host bind mounts are used. |
| `infrastructure/postgres/init-runtime-role.sql` | Creates/updates the `cifi_app` login role and grants DML only; revokes DDL on `public`, `alembic_version` writes and `audit_logs` UPDATE/DELETE/TRUNCATE. |
| `docker-compose.yml` | Unchanged local-development stack (PostgreSQL + Redis bound to loopback only). |
| `.env.example` | Documents local and production variables; copy to `.env.production`, never commit. |

## Configuration

Create a production environment file (git-ignored by `.env.*`, mode `600`):

```bash
cp .env.example .env.production
chmod 600 .env.production
# Edit every placeholder. Generate secrets with: openssl rand -hex 32
```

Required production settings (all validated at API/worker startup; startup
fails closed if required values are missing or weak):

| Variable | Notes |
|---|---|
| `ENVIRONMENT=production` | Enables production defaults (JSON logs, `Secure` cookies, `/docs` disabled, metrics disabled unless explicitly enabled). |
| `POSTGRES_PASSWORD` | Database owner password; used only by `postgres`, `migrate` and `db-init`. |
| `APP_DB_USER=cifi_app` / `APP_DB_PASSWORD` | Least-privilege runtime role used by API, worker and beat. |
| `REDIS_PASSWORD` | Broker password. Redis is queueing only; PostgreSQL is the source of truth. |
| `SECRET_KEY` | At least 32 random chars (hex recommended); used for CSRF derivation, session/token encryption key derivation and rate-limit key hashing. |
| `ORCHESTRATION_BACKEND=celery` | Required in production; the API rejects inline mode. Compose also injects `DATABASE_URL` and `REDIS_URL` for containers, overriding localhost values. |
| `FRONTEND_URL` / `GITHUB_OAUTH_REDIRECT_URI` | Set to your public HTTPS origin, e.g. `https://app.example.com` and `https://app.example.com/api/v1/auth/github/callback`. Register the callback on the GitHub OAuth App. |
| `GITHUB_OAUTH_CLIENT_ID` / `GITHUB_OAUTH_CLIENT_SECRET` | GitHub OAuth App credentials. Without them login endpoints return `503 oauth_not_configured`. |
| `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY` (or `_PATH`), `GITHUB_WEBHOOK_SECRET` | GitHub App credentials and webhook secret. Mount the PEM as a read-only secret file and use `GITHUB_APP_PRIVATE_KEY_PATH` where possible. |
| `CORS_ALLOW_ORIGINS=[]` | Keep empty for the same-origin nginx deployment. Only add origins if the API is served from a different origin. |
| `RATE_LIMIT_ENABLED=true` | Production rejects `false`. |
| `RATE_LIMIT_TRUSTED_PROXY_HOPS=1` | Compose sets `1` because frontend nginx appends the client address to `X-Forwarded-For`. If you add another trusted TLS proxy in front of nginx, update this to match exactly (never trust arbitrary client-supplied headers). |
| `LOG_STORAGE_BACKEND=local` + `LOG_STORAGE_LOCAL_ROOT=/var/lib/cifi/logs` | Default Compose setup shares the `log_data` volume between API and worker. Use `s3` for multi-host deployments or durable external storage; the image includes the S3 extra. |
| `METRICS_ENABLED=false` (default) | Keep disabled unless scraping is configured. If enabled, `METRICS_BEARER_TOKEN` (16-256 chars) is required and `/metrics` must be scraped on the internal network only. |
| `DOCS_ENABLED=false` | Default in production. Leave disabled unless you intentionally expose API docs. |

`docker-compose.prod.yml` reads service environment variables from
`.env.production` by default (override with `APP_ENV_FILE=/path/to/file` if
needed) and interpolation values from `--env-file .env.production`. The file is
passed to containers via `env_file`; it is never baked into images (both
`.dockerignore` files exclude `.env*`). A dedicated secret manager / Docker
Swarm secret / orchestrator secret store is **Planned**; the baseline is a
`0600` file on the host.

## First deployment

```bash
# 1. Build application images
docker compose --env-file .env.production -f docker-compose.prod.yml build

# 2. Start the stack. One-shot `migrate` and `db-init` run before API/worker/beat.
docker compose --env-file .env.production -f docker-compose.prod.yml up -d

# 3. Verify
docker compose --env-file .env.production -f docker-compose.prod.yml ps
curl -fsS http://127.0.0.1:8080/health
curl -fsS http://127.0.0.1:8080/health/ready
```

Startup ordering is enforced with healthchecks and completion conditions:

1. `postgres` and `redis` become healthy.
2. `migrate` runs `alembic upgrade head` as the database owner (`POSTGRES_USER`)
   and must exit `0`.
3. `db-init` runs `infrastructure/postgres/init-runtime-role.sql` as
   `postgres` via `psql` against `postgres:5432` and must exit `0`.
4. `api`, `worker` and `beat` start and connect as `cifi_app`.
5. `frontend` starts and proxies to the healthy API.

`migrate` and `db-init` are idempotent and safe to re-run on every deploy. No
application process runs migrations at startup.

The `api` healthcheck calls `/health` against `127.0.0.1:8000`; the worker
healthcheck uses `celery inspect ping`; the frontend healthcheck requests `/`
from nginx. `beat` has no healthcheck (it is a single scheduler instance and
must not be scaled horizontally).

## Database role separation

- **Owner/migration role (`POSTGRES_USER`, default `cifi`)** owns the schema and
  runs Alembic DDL. It is used only by the `migrate` job and by `db-init` to
  manage grants.
- **Runtime role (`APP_DB_USER`, default `cifi_app`)** is used by API, worker
  and beat. It receives `CONNECT`, schema `USAGE`, and `SELECT/INSERT/UPDATE/
  DELETE` on tables plus sequence usage. `CREATE` on `public` is revoked from
  `PUBLIC` and never granted to the runtime role. `INSERT/UPDATE/DELETE/
  TRUNCATE` on `public.alembic_version` and `UPDATE/DELETE/TRUNCATE` on
  `public.audit_logs` are revoked after the table-wide grant, so the runtime
  role can append audit events but cannot alter or delete them.

Verified against the running Compose stack:

| Check | Result |
|---|---|
| `has_table_privilege('cifi_app','audit_logs', ...)` SELECT/INSERT/UPDATE/DELETE/TRUNCATE | `t / t / f / f / f` |
| `audit_logs` UPDATE probe as `SET LOCAL ROLE cifi_app` | `ERROR: permission denied for table audit_logs` |
| `alembic_version` SELECT/INSERT/UPDATE as `cifi_app` | `t / f / f` |
| `has_schema_privilege('cifi_app','public','CREATE')` | `f` |
| `CREATE TABLE` probe as `SET LOCAL ROLE cifi_app` | `ERROR: permission denied for schema public` |
| DML on normal domain table (`organizations`) | `t / t / t / t` |

Limitation: the owner/migration role can still modify `audit_logs`; the
database-level append-only guarantee protects against a compromised runtime
role, not against the owner. Moving the owner credentials to an offline
migration environment and enabling PostgreSQL audit triggers are **Planned**.

## TLS, reverse proxy and ingress

TLS terminates at an external reverse proxy / load balancer / managed ingress in
front of the Compose host. The frontend container only serves plain HTTP on
`127.0.0.1:8080` for that proxy to reach. A minimal nginx TLS terminator
reference (not provisioned or TLS-tested here) is:

```nginx
server {
    listen 443 ssl http2;
    server_name app.example.com;

    ssl_certificate     /etc/letsencrypt/live/app.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/app.example.com/privkey.pem;

    add_header Strict-Transport-Security "max-age=63072000; includeSubDomains" always;

    # Never expose metrics through the public ingress.
    location = /metrics { return 404; }

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Real-IP $remote_addr;
        client_max_body_size 1m;
    }
}
server {
    listen 80;
    server_name app.example.com;
    return 301 https://$host$request_uri;
}
```

Checklist:

1. Redirect HTTP to HTTPS; only expose 443 publicly. The session cookie is
   `Secure` in production.
2. Send `X-Forwarded-Proto https`. Set `RATE_LIMIT_TRUSTED_PROXY_HOPS` to the
   exact number of proxies you control that append to `X-Forwarded-For` (Compose
   sets `1` for the bundled nginx; add one if the external TLS proxy also
   appends). With the wrong value, rate limits key on the proxy address or
   ignore the header.
3. Keep `/metrics` blocked at the public ingress. `frontend/nginx.conf` also
   returns `404` for `/metrics`. Scrape `api:8000/metrics` from inside the
   Docker network or a private monitoring network.
4. Allow only `/api/v1`, `/health`, `/health/ready` and static SPA routes through
   the frontend. `/docs`, `/redoc` and `/openapi.json` are disabled by default
   in production.
5. Do not expose PostgreSQL (`5432`) or Redis (`6379`) on any host port. The
   production Compose file does not; keep it that way if you add a proxy or
   sidecar.
6. Configure HSTS at the TLS terminator (nginx in the container intentionally
   does not, because plain HTTP between the TLS proxy and nginx would make HSTS
   misleading).

CSP on the browser-facing frontend origin (set in `frontend/nginx.conf`):
`default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors
'none'; form-action 'self'; script-src 'self'; style-src 'self'; img-src 'self'
data: https://avatars.githubusercontent.com; connect-src 'self'; font-src
'self'`. If you set a non-empty `VITE_API_BASE_URL` for a separate API origin,
add that exact origin to `connect-src` and set `CORS_ALLOW_ORIGINS` to the
frontend origin; the default same-origin deployment requires neither.

## Health, readiness and metrics

| Endpoint | Purpose | Notes |
|---|---|---|
| `GET /health` | Liveness | No database call; `200` while the process is serving. Used by the API container healthcheck. |
| `GET /health/ready` | Readiness | Static `SELECT 1` against PostgreSQL; `200` or `503`. No infrastructure details or exception text in the body. |
| `GET /metrics` | Prometheus scrape | Disabled (`404`) when `METRICS_ENABLED=false`, which is the production default. When enabled, requires `Authorization: Bearer <METRICS_BEARER_TOKEN>`, returns `Cache-Control: no-store`, and is bounded to safe labels. Not rate-limited by `/api/v1` buckets; restrict at network/ingress. Metrics are per process and reset on restart. |

Metrics scrape example from the host (API is not published, so run inside the
backend network or attach a scraper container to `ci-failure-investigator-prod_backend`):

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  exec -T api python -c \
  "import os, urllib.request; req=urllib.request.Request('http://127.0.0.1:8000/metrics', headers={'Authorization': 'Bearer ' + os.environ['METRICS_BEARER_TOKEN']}); print(urllib.request.urlopen(req).read().decode())"
```

In a real Prometheus deployment, mount the token as a file and use
`authorization.credentials_file` in the scrape config, or run the scraper on the
internal Docker network. The token is static; rotation requires updating
`METRICS_BEARER_TOKEN` and restarting `api`.

## Backup, restore and state

- **PostgreSQL** is the source of truth for tenants, installations,
  repositories, runs, jobs, logs metadata, reports, classifications,
  comparisons, evidence, hypotheses, audit logs and durable investigation jobs.
  Back it up with `pg_dump` (see [RUNBOOK.md](RUNBOOK.md)); a plain-SQL dump and
  restore into a scratch database was verified against the running stack (21
  tables including `alembic_version`, head `8b6f4c2a91d3`).
- **Raw redacted logs** live outside PostgreSQL: `log_data` volume for
  `LOG_STORAGE_BACKEND=local` (single host), or an S3-compatible bucket for
  multi-host/durable storage. Back up or enable versioning/lifecycle policies on
  the bucket; expiry metadata is in PostgreSQL and purge runs on schedule.
- **Redis** stores queue messages and rate-limit counters only; it is not a
  backup target. If Redis is lost, investigation rows remain durable in
  PostgreSQL and stale queued/running work is requeued by the Beat recovery
  task.
- Backup files contain sensitive metadata and audit data. Store them encrypted,
  off-host and access-controlled (`0600` locally); encrypted offsite backup
  automation is **Planned**.

## Security control status (Phase 17)

Implemented and verified in this phase:

- Multi-stage backend/frontend images with locked dependencies (`uv.lock`,
  `package-lock.json`), non-root runtime users (`10001` / `101`), no build tools
  in backend runtime, no `.env` files in build contexts.
- Production Compose hardening for `api`, `worker`, `beat`, `migrate` and
  `frontend`: read-only root filesystem, `/tmp` tmpfs (plus nginx cache tmpfs),
  `cap_drop: ALL`, `no-new-privileges:true`, no privileged mode, no Docker
  socket, no host bind mounts.
- Internal-only PostgreSQL/Redis (no published ports); frontend port bound to
  `127.0.0.1` by default; dedicated `edge`/`backend` bridge networks.
- Least-privilege runtime DB role; migration owner role isolated to one-shot
  jobs; `audit_logs` UPDATE/DELETE/TRUNCATE revoked from the runtime role;
  `alembic_version` writes revoked; `public` schema `CREATE` revoked.
- Static SPA served by unprivileged nginx with CSP, `X-Content-Type-Options`,
  `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`,
  `Cross-Origin-Opener-Policy`, `server_tokens off`, `/metrics` denied.
- Production defaults: JSON logs, `Secure` session cookies, docs disabled,
  metrics disabled with required bearer token if enabled, rate limiting
  required, trusted proxy hops set for the bundled reverse proxy.

**Planned / not done in Phase 17 (tracked, not claimed as implemented):**

- No public deployment, DNS, TLS certificate or real GitHub OAuth/App
  credentials were provisioned; live GitHub webhook -> worker -> report has not
  been exercised against this stack.
- Image vulnerability scanning (Trivy) and SBOM/signing are **Planned for Phase
  18 CI**; `trivy` is not installed locally and Docker Scout requires a Docker
  ID login (external credentials unavailable). Base images are version-pinned
  tags but not digest-pinned; automate digest updates/rebuilds in CI.
- PostgreSQL and Redis still run the official images with their default users
  and without read-only root filesystems or `cap_drop: ALL`; hardening them
  requires image-specific capability/volume work and is **Planned**. They do
  have `no-new-privileges:true`, no published ports and internal networks only.
- Secret delivery is a host `0600` env file; Docker secrets / orchestrator
  secret manager integration is **Planned**. TLS between API/worker and
  PostgreSQL is **Planned** (Compose network is private, but traffic is not
  TLS-encrypted).
- Backups are manual commands in the runbook; encrypted offsite backup
  automation and restore drills are **Planned**.
- Centralized log shipping/retention, worker HTTP metrics endpoint, tracing and
  alerting rules/dashboards are **Planned**; no Prometheus/Grafana stack is
  deployed.
- S3 log storage is built into the image and unit-tested with a fake client, but
  a real S3/MinIO bucket was not provisioned/tested here.
- Multi-host deployment, autoscaling, rolling zero-downtime deploys and
  Kubernetes manifests are **Planned**; the reference topology is single-host
  Compose with a shared `log_data` volume.
- Playwright E2E runs against an isolated seeded local stack, not against the
  production-style Compose stack, and is not wired into CI until Phase 18.

## Verification record (2026-12-26)

Run from the repository root with a temporary production-style env file (fake
credentials, never committed):

```text
docker compose --env-file <tmp> -f docker-compose.prod.yml config   OK
docker compose --env-file <tmp> -f docker-compose.prod.yml build    OK
docker compose --env-file <tmp> -f docker-compose.prod.yml up -d    OK
docker compose ... ps
  api       Up (healthy)
  beat      Up
  frontend  Up (healthy)   127.0.0.1:18080->8080/tcp
  postgres  Up (healthy)
  redis     Up (healthy)
  worker    Up (healthy)
migrate  exit 0 (all 5 migrations applied)
db-init  exit 0 (runtime role + grants applied)
runtime role privilege probes (see table above)                      OK
curl http://127.0.0.1:18080/             200; CSP + security headers present
curl http://127.0.0.1:18080/health       200 JSON {"status":"ok",...}
curl http://127.0.0.1:18080/health/ready 200 JSON with database check true
curl http://127.0.0.1:18080/api/v1/auth/me 401 JSON envelope (proxy works)
curl http://127.0.0.1:18080/metrics      404
metrics direct, no token                 401 Bearer (WWW-Authenticate)
metrics direct, wrong token              401 Bearer
metrics direct, good token               200 text/plain; version=0.0.4; Cache-Control: no-store
container inspect: api/worker/beat/frontend user 10001/101, read_only_rootfs true,
  cap_drop ["ALL"], privileged false, no-new-privileges true, no bind mounts, no docker.sock
log_data volume writable by uid 10001 in worker
pg_dump + restore into scratch DB: 21 tables, alembic head 8b6f4c2a91d3  OK
Playwright smoke against http://127.0.0.1:18080/: HTTP 200, login page renders,
  "Sign in with GitHub" present, no page errors, no CSP violations
    (one expected 401 from unauthenticated /api/v1/auth/me)
```

Trivy/Docker Scout image scanning was not run (tool unavailable / requires
Docker ID login); it is tracked for Phase 18 CI.
