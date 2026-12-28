# ARM64 Staging Deployment Plan

**Status:** **OWNER-APPROVED PROFILE + CONFIGURATION IMPLEMENTED IN
REPOSITORY (UNCOMMITTED)** — **NOT DEPLOYED**. No Oracle Cloud VM, DuckDNS
hostname, Caddy/TLS certificate, Cloudflare R2 bucket, GitHub OAuth/App,
webhook secret, host PEM, or production environment file has been provisioned
or exercised in this repository environment. ARM64 runtime behavior and live
R2 integration remain **UNVERIFIED**.

This plan is the deployment reference for the owner-approved zero-cost ARM64
staging target. It does not provision infrastructure, configure DNS or
certificates, create buckets/credentials, or deploy anything.

Related documents:
[STAGING_DECISION.md](STAGING_DECISION.md),
[STAGING_SECRETS_CHECKLIST.md](STAGING_SECRETS_CHECKLIST.md),
[S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md),
[GITHUB_APP_SETUP.md](GITHUB_APP_SETUP.md),
[STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md),
[PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md](PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md),
[docs/deployment/README.md](../deployment/README.md),
[docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md).

## 1. Deployment architecture

```
Internet
  │ TCP 80/443 only (SSH 22 restricted to owner IP; 5432/6379/8000/8080 closed)
  ▼
Caddy on Oracle ARM64 VM host (systemd, Let's Encrypt, HSTS, /metrics -> 404)
  │ HTTPS terminates here; reverse_proxy to loopback
  ▼
127.0.0.1:8080  frontend (nginx-unprivileged, uid 101, static SPA + headers)
  │ /api/ and /health proxies
  ▼
api (uvicorn, uid 10001) ──> postgres:5432 (internal Docker network only)
  │                      └──> redis:6379 (internal Docker network only)
  ├──> GitHub API / OAuth / App JWT (outbound HTTPS)
  └──> private Cloudflare R2 bucket (S3-compatible endpoint over HTTPS)
worker (Celery, uid 10001, concurrency 2) ──> postgres, redis, R2, GitHub API
beat   (Celery beat, uid 10001, exactly one instance) ──> postgres, redis
migrate (one-shot, DB owner) ──> alembic upgrade head
db-init (one-shot, postgres superuser) ──> least-privilege cifi_app role + grants
```

The application architecture is unchanged: one Docker Compose project on one
ARM64 host, with host-installed Caddy as the TLS-terminating ingress and a
private Cloudflare R2 bucket for redacted log bodies. PostgreSQL remains the
source of truth; Redis is broker/rate-limit state only.

## 2. Owner-approved constraints

| Constraint | Approved decision |
|---|---|
| Monthly budget | **₹0/month**; no paid services or upgrades |
| Custom domain | **Not required**; free **DuckDNS** hostname (placeholder `<staging-subdomain>.duckdns.org`) |
| Purpose | **Public portfolio demonstration** |
| Data | **Synthetic test GitHub repositories and synthetic CI logs only**; no customer data or production secrets |
| Compute target | **Oracle Cloud Always Free Ampere A1, ARM64**, targeting **2 OCPUs / 12 GB RAM**, subject to account eligibility and capacity availability |
| Application topology | **Preserve existing Docker Compose architecture**, service names, ports, networks, volumes, startup dependencies, healthchecks and hardening |
| Log storage | **Private Cloudflare R2 bucket** on the free tier |
| TLS / reverse proxy | **Host-installed Caddy** with automatic **Let's Encrypt** HTTPS |
| Trusted proxy chain | `Internet → Caddy → nginx → FastAPI` (`RATE_LIMIT_TRUSTED_PROXY_HOPS=2`) |
| PEM delivery | Read-only Compose secret from host `GITHUB_APP_PRIVATE_KEY_FILE` to `/run/secrets/github_app.pem` |

Do not change service definitions to add platform pins, public datastore ports,
paid services, a purchased domain, or a different ingress architecture without
separate owner approval.

## 3. Existing Compose services and network boundaries

`docker-compose.prod.yml` defines the preserved services:

| Service | Role / port | Networks | Published ports | Persistent state |
|---|---|---|---|---|
| `postgres` | PostgreSQL 16 (internal `5432`) | `backend` | **None** | `postgres_data` |
| `redis` | Redis 7 (internal `6379`) | `backend` | **None** | `redis_data` |
| `migrate` | One-shot `alembic upgrade head` as DB owner | `backend` | None | None |
| `db-init` | One-shot runtime-role/grants script | `backend` | None | None |
| `api` | Uvicorn/FastAPI (internal `8000`, `--no-proxy-headers`) | `backend`, `edge` | **None** (only `expose: 8000`) | `log_data` (unused for R2 bodies; mounts PEM secret) |
| `worker` | Celery worker, default concurrency 2 | `backend` | None | `log_data`; mounts PEM secret |
| `beat` | Celery beat, single instance | `backend` | None | Mounts PEM secret |
| `frontend` | nginx-unprivileged static SPA + `/api`,`/health` proxy | `edge` | **`127.0.0.1:${FRONTEND_PORT:-8080}:8080`** | None |

Preserved startup and health behavior:

- `postgres` and `redis` become healthy → `migrate` exits `0` → `db-init`
  exits `0` → `api`, `worker`, `beat` start → `frontend` becomes healthy.
- Hardening: `read_only: true`, `tmpfs: [/tmp]`, `cap_drop: [ALL]`,
  `no-new-privileges:true`, no privileged containers, no Docker socket, no host
  bind mounts (apart from the read-only Compose PEM secret). PostgreSQL/Redis
  use their minimum `cap_add` set and tmpfs paths.
- Frontend nginx blocks `/metrics` with `404` and sets CSP/security headers.
- `api` healthcheck calls `/health` on `127.0.0.1:8000`; `worker` healthcheck
  uses `celery inspect ping`; `beat` has no healthcheck and must remain one
  instance.
- PostgreSQL, Redis and FastAPI are never publicly exposed. Only host Caddy
  listens publicly on TCP 80/443 and proxies to loopback `127.0.0.1:8080`.

## 4. ARM64 static compatibility evidence

Evidence collected during the read-only Phase 23 readiness audit (static
inspection; not a runtime build or smoke in this implementation round):

| Component | Static ARM64 evidence |
|---|---|
| Base/app images | Registry manifests for pinned digest images include `linux/arm64`: `python:3.13-slim-bookworm`, `node:24-alpine`, `nginxinc/nginx-unprivileged:1.30.6-alpine`, `postgres:16-alpine`, `redis:7-alpine`, `ghcr.io/astral-sh/uv:0.13.9` |
| Caddy host package | Caddy `v2.11.9` publishes `linux_arm64` release assets (`.deb`/`.tar.gz`) |
| Python dependencies | `backend/uv.lock` includes `cp313`/`abi3` Linux `aarch64` wheels for inspected compiled runtime dependencies, including `psycopg-binary`, `pydantic-core`, `cryptography`, `cffi`, `greenlet`, `httptools`, `uvloop`, `watchfiles`, `markupsafe`, `pyyaml`, and `librt`; pure-Python packages are architecture-independent |
| Node/frontend build | `frontend/package-lock.json` includes `@rolldown/binding-linux-arm64-musl` and `lightningcss-linux-arm64-musl` (plus GNU variants) |
| Hard-coded architecture assumptions | No `amd64`/`x86_64`/`platform=linux/...` assumptions found in production Compose files, Dockerfiles or application code during the audit |

No Dockerfile changes or Compose `platform:` pins were added. The existing
pinned images advertise ARM64 manifests; do not add a platform pin merely to
force ARM64.

## 5. ARM64 runtime verification limitations

The following have **not** been executed and must not be claimed as validated:

- No native ARM64 image build has run on an Oracle Ampere A1 host.
- No ARM64 container startup, migration, healthcheck, worker task, frontend
  build or restart test has run.
- Local Docker daemon was unavailable in this environment, so no local Compose
  runtime smoke was performed for the updated configuration.
- Existing CI image builds run on amd64 and do not prove ARM64 runtime
  behavior. Prior local Compose smoke records in
  [docs/deployment/README.md](../deployment/README.md) predate the Caddy/PEM/R2
  configuration changes and were not re-run.
- Python/Node native module behavior must be validated by building natively on
  the ARM64 host (first deployment procedure in section 12).

## 6. Trusted proxy-hop configuration

The approved request chain is:

`Internet → host Caddy → frontend nginx → FastAPI`

Both Caddy and frontend nginx append the observed peer address to
`X-Forwarded-For`. `backend/app/security/client_ip.py` resolves the client as
the `N`-th entry from the right, where `N = RATE_LIMIT_TRUSTED_PROXY_HOPS`;
entries to the left are client-controlled and ignored.

Configuration now implemented in `docker-compose.prod.yml`:

```yaml
RATE_LIMIT_TRUSTED_PROXY_HOPS: "2"
```

- `api`, `worker` and `beat` receive this value through `x-backend-env`
  (`migrate` also receives the environment via `env_file` and runs with
  production validation).
- `.env.example`, deployment docs and static configuration tests reflect `2`.
- Unit tests cover the Caddy + nginx chain (a spoofed left-most header entry is
  ignored; two hops select the real client, while one hop would select Caddy's
  loopback peer).
- Do not trust arbitrary client-supplied forwarding headers; keep `2` only for
  this exact approved chain. If the ingress chain changes, update the hop count
  and tests together.

## 7. GitHub App PEM secret mounting and host permissions

Implemented in `docker-compose.prod.yml` (uncommitted pending owner review):

- Top-level file-backed Compose secret:

  ```yaml
  secrets:
    github_app_private_key:
      file: ${GITHUB_APP_PRIVATE_KEY_FILE:-/etc/cifi/github_app.pem}
  ```

- Read-only mount in **`migrate`, `api`, `worker` and `beat`**:

  ```yaml
  secrets:
    - source: github_app_private_key
      target: /run/secrets/github_app.pem
  ```

  File-backed Compose secrets are read-only bind mounts. Compose ignores
  `uid`, `gid` and `mode` for file-backed secrets (observed warning from
  Compose v2.39.2: `secrets uid, gid and mode are not supported, they will be
  ignored`), so those attributes are intentionally omitted and host ownership
  and permissions are authoritative. Do not try to fix permissions by adding
  Compose `mode`, and never make a real private key world-readable.

### 7.1 Verified container runtime identity

`backend/Dockerfile` creates group `cifi` with gid `10001` and user `cifi`
with uid `10001`, ends with `USER 10001:10001`, and defines no entrypoint
override. `migrate`, `api`, `worker` and `beat` all build from that Dockerfile
(`context: ./backend`, `dockerfile: Dockerfile`) and have no `user:` override;
local image metadata reported `User=10001:10001`. All four services therefore
run as **uid/gid `10001:10001`**. The host-permission procedure below targets
a standard Linux host running **rootful Docker without user-namespace
remapping**; see section 7.2 for rootless/userns-remap changes.

- Host-only variable: `GITHUB_APP_PRIVATE_KEY_FILE=/etc/cifi/github_app.pem`
  (default if unset; path outside the repository).
- Application variable: `GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem`
  (preserved container path; set by Compose for all four services).

### 7.2 Host-side PEM ownership and permissions

For standard Linux rootful Docker (no userns-remap), the host file must be
readable by container uid/gid `10001:10001`. Compose does not copy or chmod
the host file; the bind mount preserves host ownership/mode. Least privilege:

- Create the host directory owned by root with mode `0700` (the rootful Docker
  daemon can traverse it; containers never see the host directory):

  ```bash
  sudo install -d -o root -g root -m 0700 /etc/cifi
  ```

- If the GitHub App is **enabled**, install the real GitHub-generated PEM from
  a secure location outside the repository without printing it, then remove
  the source file. Use numeric ownership `10001:10001` and mode `0400`
  (owner-read only; `0600` also works but `0400` is least privilege):

  ```bash
  # Source path is a placeholder; never cat/echo/print the key.
  sudo install -o 10001 -g 10001 -m 0400 /secure/path/github-app.pem /etc/cifi/github_app.pem
  rm -f /secure/path/github-app.pem
  ```

- If the GitHub App is **disabled** (`GITHUB_APP_ID` unset), create a
  zero-byte non-secret placeholder with the same ownership and mode so Compose
  can create containers even though the app never reads/parses it:

  ```bash
  sudo install -o 10001 -g 10001 -m 0400 /dev/null /etc/cifi/github_app.pem
  ```

  This placeholder contains no key material, is safe only while
  `GITHUB_APP_ID` is unset, and **does not validate a real GitHub App
  integration**. Do not generate key-shaped placeholder content in the
  repository or anywhere else.

- Verify ownership and permissions **without reading or printing the key**:

  ```bash
  sudo stat -c '%u:%g %a %n' /etc/cifi/github_app.pem
  # Expected: 10001:10001 400 /etc/cifi/github_app.pem
  sudo namei -l /etc/cifi/github_app.pem   # path metadata only
  ```

  After startup, verify only metadata/readability inside a container (never
  print the file contents):

  ```bash
  $CIFI_COMPOSE exec -T api stat -c '%u:%g %a %n' /run/secrets/github_app.pem
  $CIFI_COMPOSE exec -T api python -c "import os; print('readable=', os.access('/run/secrets/github_app.pem', os.R_OK))"
  ```

  On standard Linux rootful Docker the container should see the same
  `10001:10001` owner and read-only mode; the mount is read-only regardless of
  host write bits.

### 7.3 Rootless Docker and user-namespace remapping

Rootless Docker and rootful Docker with `userns-remap` map container uid/gid
`10001:10001` to a **mapped host uid/gid** (usually the subordinate range from
`/etc/subuid` and `/etc/subgid`, conventionally `start + 10001`; values differ
per host and must not be assumed). In those configurations:

- Determine the actual mapped host uid/gid from the daemon's user-namespace
  configuration (`/etc/docker/daemon.json` `userns-remap`, `/etc/subuid`,
  `/etc/subgid`, or the daemon/rootless namespace `uid_map`/`gid_map`).
- Own the host file by that mapped host uid:gid with mode `0400`; ensure the
  host directory is traversable by the mapped uid/gid. Do not blindly use
  `10001:10001` or make the key world-readable.
- Verify with a temporary **non-secret** fixture mounted into a container
  running as uid/gid `10001:10001` before installing the real PEM. If the
  mapping cannot be determined or verified, stop and resolve it before staging.
- Docker Desktop's file-sharing layer does not preserve standard Linux
  bind-mount ownership semantics (a local fixture probe showed container-user
  ownership translation and another container uid could read the fixture), so
  it cannot prove Linux host least-privilege behavior. Rootless/userns-remap
  host validation remains an owner/operator check on the target Linux host.

### 7.4 Optional GitHub App behavior and Compose file requirement

- **Optional behavior (verified by code inspection/tests):** GitHub App
  credentials are genuinely optional. When `GITHUB_APP_ID` is unset, settings
  validation does not read or parse `GITHUB_APP_PRIVATE_KEY_PATH`,
  `github_app_configured` is `False`, `get_github_app_client` raises
  `GitHubAppNotConfiguredError` before reading the PEM, and installation
  endpoints return `503 github_app_not_configured`. OAuth login works
  independently. The migration job (`alembic/env.py` -> `get_settings()`)
  uses the same validation and likewise does not read the PEM when
  `GITHUB_APP_ID` is unset.
- When `GITHUB_APP_ID` is set, missing, unreadable, empty/whitespace-only or
  invalid (non-PEM/non-RSA) private key content fails settings validation
  closed with a clear `ValidationError` that does not echo key content;
  production also requires `GITHUB_WEBHOOK_SECRET`.
- **Compose requirement:** `docker compose config` interpolation validates
  without the host file, but container creation/`up` requires the declared
  secret source to exist even when the GitHub App is intentionally unused.
  Compose file-backed secrets have no optional-file switch; environment-sourced
  secrets, bind mounts or split override files were evaluated but not adopted
  because they would change the approved single-file/host-only secret
  contract. If the App is disabled, use the empty placeholder above; if
  enabled, provide the real PEM and configure `GITHUB_APP_ID`,
  `GITHUB_APP_SLUG` and `GITHUB_WEBHOOK_SECRET`.
- **Validation status:** static Compose config validation and a temporary
  non-secret fixture runtime probe were performed locally on Docker Desktop
  (macOS). The probe confirmed the read-only mount (write failed with EROFS)
  and that Compose ignores file-secret `uid`/`gid`/`mode`; it did **not**
  validate standard Linux host ownership isolation, ARM64, or a real GitHub
  App. First staging deployment must perform the host metadata/readability
  checks above without printing the key.
- Inline `GITHUB_APP_PRIVATE_KEY` remains a non-Compose alternative and takes
  precedence when set in the application configuration; preserve the existing
  GitHub App authentication implementation. Local development
  (`docker-compose.yml`) does not declare this secret and is unaffected.

## 8. Caddy and DuckDNS configuration plan

Status: **PLAN ONLY — NOT PROVISIONED OR TLS-TESTED.**

- Register a free DuckDNS subdomain `<staging-subdomain>.duckdns.org` owned by
  the owner and point its A/AAAA record at the Oracle VM public IP; verify
  propagation. Keep the DuckDNS token out of the repository and logs.
- Install the official ARM64 Caddy package on the Oracle ARM64 host and run it
  as a systemd service so it can bind public TCP 80/443. Keep frontend
  Compose publish bound to `127.0.0.1:${FRONTEND_PORT:-8080}`.
- Oracle VCN security list/NSG and host firewall: allow public TCP 80/443 only;
  restrict SSH 22 to the owner's IP; do not expose 5432, 6379, 8000 or 8080.
- Illustrative Caddyfile (placeholder hostname only; owner supplies
  `CIFI_HOSTNAME` in the Caddy/systemd environment):

  ```caddyfile
  {$CIFI_HOSTNAME} {
      header Strict-Transport-Security "max-age=63072000; includeSubDomains"

      @metrics path /metrics /metrics/*
      respond @metrics 404

      reverse_proxy 127.0.0.1:8080

      log {
          output stdout
          format json
      }
  }
  ```

- Caddy obtains/renews Let's Encrypt certificates automatically, redirects HTTP
  to HTTPS, sets HSTS, and denies `/metrics`. `frontend/nginx.conf` continues
  to deny `/metrics` and serve SPA/API/health routes.
- Note: nginx overwrites `X-Forwarded-Proto` with `$scheme` (`http`) on the
  loopback hop; application code inspection found no path relying on
  `X-Forwarded-Proto` for cookies, redirects or HSTS. Document and revisit if
  future code depends on forwarded scheme.

## 9. Cloudflare R2 configuration

Status: **CONFIGURATION DOCUMENTED/PASSED IN COMPOSE — LIVE R2 VERIFICATION
PENDING.** R2 is not operationally verified.

Approved staging profile in the host-only env file (placeholders only):

```dotenv
LOG_STORAGE_BACKEND=s3
LOG_S3_BUCKET=<staging-logs-bucket>
LOG_S3_PREFIX=logs
LOG_S3_REGION=auto
LOG_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com
LOG_S3_ACCESS_KEY_ID=<r2-access-key-id>
LOG_S3_SECRET_ACCESS_KEY=<r2-secret-access-key>
LOG_S3_USE_SSL=true
LOG_S3_SERVER_SIDE_ENCRYPTION=false
AWS_REQUEST_CHECKSUM_CALCULATION=when_required
AWS_RESPONSE_CHECKSUM_VALIDATION=when_required
LOG_RETENTION_DAYS=30
```

- Keep the R2 bucket **private** (no `r2.dev` public development access and no
  public custom domain). Create an R2 S3 API token scoped to the staging
  bucket with Object Read & Write permission; store keys only in the host
  secret store. Use the standard endpoint for a normal bucket or Cloudflare's
  jurisdiction endpoint for a jurisdiction-specific bucket.
- `LOG_S3_SERVER_SIDE_ENCRYPTION=false` is required for R2 because R2 does not
  implement the SSE-S3 `x-amz-server-side-encryption` PutObject header while
  automatically encrypting all objects at rest with AES-256 using
  Cloudflare-managed keys. The application default stays `true` for AWS
  S3/MinIO.
- `AWS_REQUEST_CHECKSUM_CALCULATION=when_required` and
  `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required` avoid full-object CRC-32
  checksum behavior that R2's compatibility table does not support; pinned
  `boto3`/`botocore` `1.45.6` defaults to `when_supported`.
- Production Compose passes all three settings via `x-backend-env` using
  pass-through defaults (`true`, `when_supported`, `when_supported`) so
  ordinary AWS S3/MinIO behavior is preserved; the R2 values come from the
  staging env file. No R2 account ID, endpoint, bucket or key is hard-coded.
- Not provisioned/executed: bucket creation, private access confirmation,
  token creation, lifecycle/versioning choices, live put/get/delete/purge and
  failure/retry tests. Follow [S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md)
  section 4 once the bucket exists.

## 10. Oracle VM prerequisites

All items are **OWNER-PROVISIONED AND CURRENTLY ABSENT**:

- Oracle Cloud account eligible for **Always Free Ampere A1** compute; capacity
  for 2 OCPUs / 12 GB RAM is subject to availability and must not be obtained
  through a paid upgrade. If capacity is unavailable, wait/retry or ask the
  owner; do not purchase.
- ARM64 OS image (for example an ARM64 Ubuntu/Oracle Linux image) and SSH key
  access owned by the operator.
- Docker Engine and Compose v2 installed and working on the VM.
- Outbound HTTPS to GitHub (`api.github.com`, OAuth endpoints), Cloudflare R2
  endpoint and Let's Encrypt/ACME endpoints.
- Inbound firewall/security rules: public TCP 80/443 only; SSH 22 restricted to
  owner IP; no public 5432/6379/8000/8080.
- Host disk within the Always Free allowance for Docker images, PostgreSQL,
  Redis and any local log volume. No capacity/load benchmark has been run;
  record actual memory/CPU/disk usage during first deployment.
- Host-installed Caddy ARM64 package and systemd unit; DuckDNS hostname and
  token managed by owner.
- Host-only secret locations prepared with restrictive permissions:
  `.env.production` (`0600`) and GitHub App PEM (owned by `10001:10001` with
  mode `0400` on standard Linux rootful Docker, or the mapped host uid/gid
  under rootless/userns-remap; outside repository).

## 11. Host-only secrets and environment-variable contract

No real values are stored in the repository; see
[STAGING_SECRETS_CHECKLIST.md](STAGING_SECRETS_CHECKLIST.md) for the full
placeholder table. Core contract:

| Location | Variable / file | Placeholder / rule |
|---|---|---|
| Host env file (mode `0600`) | `APP_DB_USER` / `APP_DB_PASSWORD` | `cifi_app` / `<random-runtime-db-password>` |
| Host env file | `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `cifi` / `<random-owner-db-password>` / `cifi` |
| Host env file | `REDIS_PASSWORD` | `<random-redis-password>`; Compose builds URLs |
| Host env file | `SECRET_KEY` | at least 32 random chars (`openssl rand -hex 32`) |
| Host env file | `FRONTEND_URL` / `GITHUB_OAUTH_REDIRECT_URI` | `https://<staging-subdomain>.duckdns.org` and `.../api/v1/auth/github/callback` |
| Host env file | `GITHUB_OAUTH_CLIENT_ID` / `GITHUB_OAUTH_CLIENT_SECRET` | staging OAuth App placeholders |
| Host env file | `GITHUB_APP_ID` / `GITHUB_APP_SLUG` / `GITHUB_WEBHOOK_SECRET` | staging GitHub App placeholders |
| Host env file | `GITHUB_APP_PRIVATE_KEY_PATH` | `/run/secrets/github_app.pem` (Compose sets it; keep aligned) |
| Host-only Compose interpolation | `GITHUB_APP_PRIVATE_KEY_FILE` | `/etc/cifi/github_app.pem` (default; PEM outside repo) |
| Host-only file | `/etc/cifi/github_app.pem` | real GitHub-generated PEM when App enabled; if App intentionally disabled, zero-byte empty placeholder file owned by `10001:10001`, mode `0400` (standard Linux rootful Docker; mapped uid/gid for rootless/userns-remap) is safe and contains no key material; never committed/printed |
| Host env file | `LOG_STORAGE_BACKEND` / `LOG_S3_*` / AWS checksum vars | R2 profile in section 9; placeholders only |
| Host env file | `CORS_ALLOW_ORIGINS=[]`, `ENVIRONMENT=production`, `ORCHESTRATION_BACKEND=celery`, `RATE_LIMIT_ENABLED=true` | Compose injects/validation enforces |
| Host env file | `METRICS_ENABLED=false` (default) / optional `METRICS_BEARER_TOKEN` | keep disabled unless scraping approved |
| Dockerfile/secrets | `.env`, `.env.production`, PEM, keys | must never be baked into images; `.dockerignore` excludes `.env*` |

Keep the PEM and `.env.production` out of git, chat, logs, screenshots and
image build contexts. The local development `.env` is development-only and was
not read in this round.

## 12. First ARM64 deployment procedure

Status: **NOT EXECUTED** — run only after owner approval, infrastructure and
secrets exist, and the uncommitted configuration changes are reviewed and
approved for commit/deploy.

1. **Owner preflight:** approve the to-be-deployed commit and deployment
   window; confirm Oracle ARM64 VM, DuckDNS record, Caddy/TLS, VCN/host
   firewall, private R2 bucket/token, GitHub OAuth App/GitHub App/webhook, host
   PEM and host-only `.env.production` are in place and verified.
2. **Verify host architecture and tools:** `uname -m` reports `aarch64`/`arm64`;
   Docker Engine and `docker compose version` are present; outbound HTTPS works
   to GitHub, R2 endpoint and Let's Encrypt.
3. **Prepare host files (outside repo):** create `/etc/cifi` (`root:root`,
   `0700`) and install `/etc/cifi/github_app.pem` owned by `10001:10001`
   (or mapped host uid/gid under rootless/userns-remap) with mode `0400` when
   the GitHub App is enabled, or a zero-byte empty placeholder with the same
   ownership/mode if the App is intentionally disabled (Compose still requires
   the source path to exist); verify metadata only (`stat -c '%u:%g %a %n'`),
   never print the key; staging env file mode `0600` with placeholders
   replaced locally; confirm `git check-ignore` covers the env file and no
   PEM/key material is in the repo.
4. **Review/checkout approved commit:** deploy only the owner-approved commit
   (the current implementation changes are uncommitted until approved); record
   commit SHA and image IDs.
5. **Validate Compose without printing secrets:**

   ```bash
   docker compose --env-file <host-env-file> -f docker-compose.prod.yml config >/dev/null
   ```

6. **Build natively on ARM64 (no cross-build platform pin):**

   ```bash
   docker compose --env-file <host-env-file> -f docker-compose.prod.yml build
   ```

7. **Start the stack after `migrate`/`db-init` assumptions are verified:**

   ```bash
   docker compose --env-file <host-env-file> -f docker-compose.prod.yml up -d
   docker compose --env-file <host-env-file> -f docker-compose.prod.yml ps -a
   ```

   Confirm `migrate` and `db-init` exit `0`, `postgres`/`redis`/`api`/`worker`/
   `frontend` become healthy (or running for `beat`), and `frontend` is bound
   only to `127.0.0.1:8080`.
8. **Configure/verify Caddy and DNS:** install Caddyfile from section 8 with
   owner's real DuckDNS hostname in the Caddy environment, start/reload Caddy,
   confirm Let's Encrypt certificate issuance, HTTP→HTTPS redirect, HSTS and
   `/metrics` denial; confirm only 80/443 are public and SSH is restricted.
9. **Smoke checks over loopback first, then HTTPS:** `/health`,
   `/health/ready`, `/api/v1/auth/me` (401 envelope when signed out), `/metrics`
   (404 publicly), headers/CSP, and basic SPA render.
10. **Exercise live integrations only with synthetic data:** GitHub OAuth
    login/logout, GitHub App install/sync/uninstall, signed webhook delivery →
    Celery worker → report, log retrieval and R2 save/read/delete/purge, backup
    drill and rollback per [STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md).
11. **Record redacted evidence** (commands, timestamps, commit/image IDs,
    outcomes; no secret values/keys/raw secret-bearing logs) and update the
    readiness matrix only with executed evidence.

## 13. Validation checklist

Repository/static checks (actual results recorded in
[PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md](PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md)):

- [x] Production Compose syntax/interpolation validated with placeholder env
  and without displaying secrets (`docker compose config >/dev/null`).
- [x] All four backend services (`migrate`, `api`, `worker`, `beat`) receive
  the read-only PEM mount; datastore/frontend services do not.
- [x] Secret target `/run/secrets/github_app.pem` matches
  `GITHUB_APP_PRIVATE_KEY_PATH`.
- [x] Frontend remains loopback-bound; PostgreSQL and Redis remain unexposed.
- [x] `RATE_LIMIT_TRUSTED_PROXY_HOPS` is `2`; static + client-IP unit tests
  cover the Caddy + nginx chain.
- [x] R2 compatibility settings are present in production Compose with
  AWS S3/MinIO-safe defaults and `.env.example` R2 profile.
- [x] Relevant backend tests (deployment config, rate limit, S3 storage/config)
  and documentation quality tests executed; see implementation report for
  commands/counts.
- [ ] Native ARM64 build succeeds on Oracle Ampere A1 host (not executed).
- [ ] ARM64 container startup/migrations/healthchecks/worker/frontend smoke
  (not executed; Docker daemon unavailable and no VM).
- [ ] Caddy + DuckDNS + Let's Encrypt certificate/HTTPS/HSTS/`/metrics` block
  verified publicly (not executed; no host/DNS/certificate).
- [ ] Real GitHub OAuth/App/webhook → worker → report path (not executed; no
  credentials/host).
- [ ] Real private Cloudflare R2 put/get/delete/purge/retry with pinned
  botocore checksum settings (not executed; no bucket/token).
- [ ] Backup/restore drill, rollback and secret rotation on the ARM64 staging
  host (not executed).
- [ ] No secrets in logs, image layers, process output or repository (to be
  re-verified on staging; repository contains placeholders only).

## 14. Backup, rollback and teardown procedures

See [docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md) and
[BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md) for full
commands; key points:

- **Backup:** `pg_dump` as DB owner before schema changes, stored encrypted and
  off-host; restore drill into a scratch database first. PostgreSQL is the
  source of truth. Raw redacted log objects live in the private R2 bucket (or
  `log_data` if local mode is used) and must be backed up/lifecycle-managed
  separately; Redis is not a backup target. Host `.env.production`, PEM and
  `SECRET_KEY` require secure escrow: restoring DB without the original
  `SECRET_KEY` loses encrypted OAuth tokens.
- **Rollback:** stop traffic at Caddy or scale `frontend` to `0`; redeploy the
  previous known-good commit/images (record image IDs); if a migration is not
  backwards compatible, restore the pre-deploy backup into a fresh database and
  restart `api`/`worker`/`beat`; verify health/login/read/worker logs. Do not
  run untested downgrades.
- **Teardown (owner-requested or end of validation window):** remove public
  Caddy traffic / stop Caddy and Compose; revoke/delete staging GitHub OAuth
  App and GitHub App, uninstall app installations and remove webhook; remove
  DuckDNS record/token and TLS state; delete staging R2 bucket only after
  confirming evidence is no longer needed and revoke its API token; remove
  Oracle VM/associated Always Free resources if no longer required; rotate any
  exposed credential; record teardown without copying secret values.

## 15. Remaining blockers and approval gates

**Currently blocking any deployment:**

- Uncommitted implementation changes need owner review and explicit
  commit/push/deploy approval.
- Oracle Cloud Always Free Ampere A1 ARM64 VM (2 OCPU/12 GB target) not
  provisioned; eligibility/capacity and SSH access unavailable.
- DuckDNS hostname/token/DNS records and public TCP 80/443 ingress not
  configured; SSH/firewall rules not verified.
- Caddy ARM64 not installed/configured; Let's Encrypt certificate not issued.
- Cloudflare R2 private bucket, scoped API token, endpoint/account ID and live
  storage verification absent.
- Staging GitHub OAuth App, GitHub App, webhook secret, PEM key and
  callback/setup/webhook configuration absent.
- Host-only `.env.production` and host `/etc/cifi/github_app.pem` absent;
  `docker compose up` on production Compose requires the declared secret source
  file. A zero-byte empty placeholder is safe when the App is intentionally
  disabled; a real GitHub-generated PEM is required when enabling it.
- ARM64 native build/runtime validation not executed; live GitHub/R2/ingress,
  backup/restore, rollback and teardown drills not executed.
- Repository settings: owner reports (2026-12-27) Dependency graph, Dependabot
  alerts/security updates, secret scanning/push protection (where available)
  and `main` branch protection requiring the six CI checks with force-push/
  deletion blocking are configured. Dependency graph is independently
  corroborated (public `/dependency-graph/sbom` returns `200`; dependency-graph
  update runs succeeded); branch protection/required checks and the other
  security toggles remain owner-reported (unauthenticated API `401`), and a
  post-enablement PR dependency-review run is still pending. Dependabot PR
  triage (13 open PRs) and the license decision remain owner actions.
- Observability baseline, backup RPO/RTO and deployment window approvals remain
  open.

**Approval gates:**

1. Owner reviews the uncommitted diff/report and approves next action
   (commit/push or further changes); do not commit or push without explicit
   approval.
2. Owner provisions infrastructure/credentials and approves a bounded public
   deployment window using synthetic data only.
3. Native ARM64 deployment and validation checklist execute; evidence recorded;
   readiness matrix updated only from executed evidence.
