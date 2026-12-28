# Staging Decision and Environment Boundary

**Status:** **OWNER DECISIONS APPROVED — CONFIGURATION IMPLEMENTED IN
REPOSITORY** + **INFRASTRUCTURE REQUIRED** — the owner approved the zero-budget
ARM64 staging profile and the proposed configuration/docs changes were
implemented locally. No staging host, DNS, certificate, bucket or credential
has been provisioned, and no public deployment has occurred.

**Short answer:** The application is **still not ready to be staged today**
because no Oracle ARM64 host/SSH access, DuckDNS hostname, TLS certificate,
GitHub OAuth/App credentials, webhook secret, PEM file or Cloudflare R2 bucket
exists, and no live integration has been exercised. The repository now
implements the approved proxy-hop (`2`), read-only GitHub App PEM Compose
secret, R2 compatibility environment settings and deployment documentation,
so the remaining work is owner provisioning, approval to deploy, native ARM64
first deployment and live validation in
[STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md). This
document does not provision anything or deploy anything publicly.

Companion documents:

- [PRODUCTION_READINESS_MATRIX.md](../../PRODUCTION_READINESS_MATRIX.md)
- [PHASE_23_INITIAL_AUDIT.md](PHASE_23_INITIAL_AUDIT.md)
- [GITHUB_APP_SETUP.md](GITHUB_APP_SETUP.md)
- [STAGING_SECRETS_CHECKLIST.md](STAGING_SECRETS_CHECKLIST.md)
- [S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md)
- [BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md)
- [OBSERVABILITY_READINESS.md](OBSERVABILITY_READINESS.md)
- [docs/deployment/README.md](../deployment/README.md) and
  [docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md)

## 1. Current verified state

Inspected on 2026-12-27 at repository HEAD `5ff53f7` (`main...origin/main`,
337 tracked files, 29 commits), plus the uncommitted Phase 23 documentation and
the subsequent uncommitted configuration/docs/test implementation described in
[PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md](PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md):

| Area | Current state | Classification |
|---|---|---|
| Product code and automated tests | Deterministic pipeline, API, worker, frontend and security baseline implemented; prior local backend 564 passing tests and frontend 12 tests; CI six-job run `52060368526` and CodeQL run `52060368511` on `5ff53f7` both completed `success` (observed via public GitHub API) | **VERIFIED COMPLETE** for CI/automated baseline; live integrations below remain unvalidated |
| Production-style Compose reference | `docker-compose.prod.yml` defines internal PostgreSQL/Redis, one-shot `migrate` + `db-init`, hardened `api`/`worker`/`beat`/`frontend`; only frontend is published on loopback `127.0.0.1:8080`; now also sets trusted proxy hops `2` for Caddy + nginx, mounts the GitHub App PEM read-only via file-backed Compose secret (Compose ignores `uid`/`gid`/`mode`; host ownership `10001:10001` mode `0400` on standard Linux rootful Docker, mapped host uid/gid under rootless/userns-remap), and passes R2 compatibility settings with AWS S3/MinIO defaults preserved | **IMPLEMENTED — LIVE VERIFICATION PENDING** on a target host |
| GitHub OAuth login | Code, fake-transport tests and seeded-session E2E exist; no real OAuth App credentials exercised | **IMPLEMENTED — LIVE VERIFICATION PENDING** |
| GitHub App, webhooks and workflow/log sync | Code and fake-client/fake-payload tests exist; no real GitHub App, installation or delivery exercised; PEM Compose secret mount now implemented | **IMPLEMENTED — LIVE VERIFICATION PENDING** |
| S3-compatible log storage | Adapter exists with injected fake client and SSE-S3 default; image includes `s3` extra; Cloudflare R2 profile configured/documented; no real bucket exercised | **IMPLEMENTED — LIVE VERIFICATION PENDING** |
| Public host, DNS, TLS, reverse proxy, WAF | Not provisioned; owner approved Oracle Always Free ARM64 + free DuckDNS + host-installed Caddy/Let's Encrypt design documented | **INFRASTRUCTURE REQUIRED** |
| Staging secrets and `.env.production` | Not provisioned; local `.env` is development-only and git-ignored; no production values exist in the repo; PEM host path contract documented | **CONFIGURATION REQUIRED** |
| Repository settings | **Owner-reported (2026-12-27):** Dependency graph, Dependabot alerts/security updates, secret scanning/push protection (where available) and `main` branch protection requiring the six CI checks with force pushes/deletion blocked are configured. Dependency graph is independently corroborated by public `/dependency-graph/sbom` returning `200` SPDX JSON and dependency-graph update runs completing `success`; branch protection/required checks and the remaining security toggles are owner-reported only (unauthenticated branch-protection API returns `401`), and a post-enablement PR dependency-review run is still pending. 13 open Dependabot PRs remain for owner triage. | **IMPLEMENTED — LIVE VERIFICATION PENDING** (owner-reported configuration; independent verification/post-enablement PR run pending) |
| Automated backups, secret manager, centralized observability, registry/signing/CD | Not implemented; manual runbook, host `0600` env file + PEM Compose secret, stdout logs/metrics and local image builds only | **ENGINEERING REQUIRED** |
| Staging provider, budget and deployment window | Owner approved ₹0/month, no purchased domain, public portfolio demonstration, synthetic data only, Oracle Always Free Ampere A1 ARM64 2 OCPU/12 GB target (subject to eligibility/capacity), private Cloudflare R2 bucket, free DuckDNS hostname, host-installed Caddy/Let's Encrypt, preserving existing Compose architecture; infrastructure not provisioned | **OWNER DECISIONS APPROVED — PROVISIONING/DEPLOY APPROVAL PENDING** |

Historical local Compose smoke and restore evidence from Phase 17/19 is
recorded in [docs/deployment/README.md](../deployment/README.md). It was not
re-executed in this round; a later final-review round ran a bounded Docker
Desktop non-secret fixture probe (read-only mount confirmed; Docker Desktop
does not validate standard Linux host permission isolation), so the updated
Compose configuration has otherwise been validated statically/config-wise,
not started.

## 2. Owner-approved staging profile

The owner has approved a bounded **Option B** single-host staging profile: a
public HTTPS portfolio demonstration on Oracle Cloud Always Free, using the
existing Docker Compose architecture. No paid service, purchased domain or
external account action is authorized by this decision.

| Decision | Owner-approved value |
|---|---|
| Monthly budget | **₹0/month** |
| Custom domain | **Not required** |
| Purpose | **Public portfolio demonstration** |
| Data policy | **Synthetic test GitHub repositories and synthetic CI logs only**; no customer data or production secrets |
| Compute target | **Oracle Cloud Always Free Ampere A1, ARM64**, targeting **2 OCPUs / 12 GB RAM**, subject to account eligibility and capacity availability; do not upgrade to paid capacity |
| Topology | **Preserve existing Docker Compose services, ports, networks, volumes, startup order and hardening** |
| Log storage | **Private Cloudflare R2 bucket** (S3-compatible API, bucket kept private, R2 API token in host secret store) |
| Hostname | **Free DuckDNS hostname** `https://<staging-subdomain>.duckdns.org` (placeholder; not created) |
| Reverse proxy / TLS | **Host-installed Caddy** with automatic **Let's Encrypt** HTTPS in front of loopback `127.0.0.1:8080`; ports 80/443 public only |
| PEM delivery | **Read-only Compose secret** from host path `GITHUB_APP_PRIVATE_KEY_FILE` (default `/etc/cifi/github_app.pem`) to `/run/secrets/github_app.pem` in `migrate`/`api`/`worker`/`beat` |
| Trusted proxy chain | `Internet → Caddy → nginx → FastAPI` with `RATE_LIMIT_TRUSTED_PROXY_HOPS=2` |

Configuration and documentation for this profile have been implemented in the
repository (uncommitted, awaiting owner review); full plan and procedures are
in [ARM64_STAGING_DEPLOYMENT.md](ARM64_STAGING_DEPLOYMENT.md). Remaining owner
decisions/approvals (license, Dependabot triage, repository security settings,
observability baseline, backup RPO/RTO, and explicit approval to deploy) stay
open and are listed in sections 4-5 below and in
[PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md](PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md).

## 3. Environment boundary and architecture (baseline)

```
Internet
  │ HTTPS 443 (host Caddy, Let's Encrypt, DuckDNS; HSTS; /metrics -> 404)
  ▼
127.0.0.1:8080  frontend (nginx-unprivileged, CSP, /metrics -> 404)
  │ /api/ and /health proxies
  ▼
api container ──> postgres (internal Docker network only)
  │          └──> redis (internal Docker network only, broker + rate limits)
  ├──> GitHub API / OAuth / App JWT (outbound HTTPS)
  └──> private Cloudflare R2 bucket (S3-compatible; staging profile)
worker + beat (Celery; Beat exactly one instance) ──> postgres, redis, R2, GitHub API
migrate (one-shot, DB owner) and db-init (one-shot, runtime grants)
```

Boundaries to preserve in staging:

1. Only HTTPS 443 is public at the ingress; frontend remains bound to
   `127.0.0.1:8080`. PostgreSQL/Redis expose no host ports.
2. `/metrics` returns 404 through frontend nginx and must also be denied at the
   external ingress; scrapes happen only over a trusted internal network with
   the bearer token when metrics are enabled.
3. `/health` and `/health/ready` remain the liveness/readiness probes; docs
   endpoints remain disabled (`DOCS_ENABLED=false`) unless explicitly approved.
4. Same-origin deployment: `CORS_ALLOW_ORIGINS=[]` and empty/omitted
   `VITE_API_BASE_URL` (Compose build arg is already `""`). If the owner chooses
   separate origins, update CSP `connect-src`, `CORS_ALLOW_ORIGINS` and rebuild
   the frontend image.
5. `ENVIRONMENT=production` is hard-coded for the Compose application services
   (`api`, `worker`, `beat`, `migrate`). Staging on this reference topology
   therefore runs with production-mode defaults and fail-closed validation
   (secure cookies, HSTS, JSON logs, docs off, eager Celery rejected, rate
   limiting required); do not weaken these to make staging pass.
6. `docker-compose.prod.yml` now mounts the GitHub App PEM read-only as the
   `github_app_private_key` Compose secret at `/run/secrets/github_app.pem` for
   `migrate`, `api`, `worker` and `beat`, and sets
   `GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem`. The host source
   path is `GITHUB_APP_PRIVATE_KEY_FILE` (default `/etc/cifi/github_app.pem`),
   kept outside the repository owned by `10001:10001` with mode `0400` under
   a `root:root` `0700` directory on standard Linux rootful Docker (no
   userns-remap; rootless/userns-remap requires the mapped host uid/gid).
   File-backed Compose secrets are bind mounts: Compose ignores `uid`, `gid`
   and `mode`, so host ownership/mode are authoritative. Compose requires
   the source file to exist at container creation even when GitHub App
   credentials are intentionally unused; `docker compose config` still
   validates without it. GitHub App credentials are optional: when
   `GITHUB_APP_ID` is unset, settings validation, `github_app_configured` and
   `get_github_app_client` (and therefore `migrate`) do not read the PEM path,
   and installation endpoints stay disabled (503). For an intentionally
   disabled GitHub App, a zero-byte empty non-secret host placeholder file at
   `GITHUB_APP_PRIVATE_KEY_FILE` (owned `10001:10001`, mode `0400` on standard
   Linux rootful Docker or mapped host uid/gid for rootless/userns-remap,
   outside repo) satisfies Compose safely and does not validate a real GitHub
   App integration; when enabled, use the real GitHub-generated PEM (missing,
   unreadable, empty/whitespace or invalid PEM fails startup validation
   closed). Inline `GITHUB_APP_PRIVATE_KEY` remains an alternative for
   non-Compose runs. See [GITHUB_APP_SETUP.md](GITHUB_APP_SETUP.md).
7. Redis is not a backup target; PostgreSQL is the source of truth. The
   approved staging profile stores redacted log bodies in a private Cloudflare
   R2 bucket (`LOG_STORAGE_BACKEND=s3`, `LOG_S3_SERVER_SIDE_ENCRYPTION=false`,
   `AWS_REQUEST_CHECKSUM_CALCULATION=when_required`,
   `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required`); the shared `log_data`
   volume remains mounted but is unused for S3 log bodies. Live R2
   save/read/delete/purge validation is still pending
   ([S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md)).

## 4. Preconditions before staging can start

Owner decisions below are approved; credentials, infrastructure and a few
governance decisions remain open. No values are requested in chat.

### Owner decisions and approvals

- [x] Approve bounded staging option B, provider/budget/domain scope: Oracle
      Cloud Always Free Ampere A1 ARM64 (2 OCPU/12 GB target, subject to
      eligibility and capacity), ₹0/month, no purchased domain, public
      portfolio demonstration, preserve existing Compose architecture.
- [x] Approve the staging data policy: synthetic/test GitHub repositories and
      synthetic CI logs only; no customer data or production secrets.
- [x] Approve PEM delivery via read-only Compose secret from
      `GITHUB_APP_PRIVATE_KEY_FILE` (default `/etc/cifi/github_app.pem`) to
      `/run/secrets/github_app.pem`; owner owns rotation.
- [x] Decide staging log storage: private Cloudflare R2 bucket on the free
      tier, using the documented R2 compatibility settings.
- [x] Approve free DuckDNS hostname and host-installed Caddy with Let's
      Encrypt for HTTPS.
- [ ] Decide license terms before any public source distribution
      ([LICENSE_DECISION.md](LICENSE_DECISION.md)).
- [ ] Decide whether to enable repository security settings and branch
      protection, and whether to merge/defer Dependabot PRs
      ([DEPENDABOT_REVIEW.md](DEPENDABOT_REVIEW.md)).
- [ ] Decide staging observability baseline: accepted local stdout/metrics
      baseline or platform integration (see
      [OBSERVABILITY_READINESS.md](OBSERVABILITY_READINESS.md)).
- [ ] Decide backup/RPO/RTO expectations for staging and production
      ([BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md)).
- [ ] Approve the specific GitHub test account/organization and staging
      deployment window, and explicitly authorize deploying the public stack.

### Credentials and external configuration (owner provisioned)

- [ ] OAuth App for staging with callback
      `https://<staging-host>/api/v1/auth/github/callback`; values exported as
      `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`,
      `GITHUB_OAUTH_REDIRECT_URI`, `FRONTEND_URL`.
- [ ] GitHub App for staging (read-only Actions/Metadata, events
      `installation`, `installation_repositories`, `workflow_run`,
      `workflow_job`, `ping` handled) with setup URL
      `https://<staging-host>/api/v1/github/install/callback`, webhook URL
      `https://<staging-host>/api/v1/webhooks/github`, and a generated
      `GITHUB_WEBHOOK_SECRET`; values `GITHUB_APP_ID`, `GITHUB_APP_SLUG`,
      private key via the approved delivery method.
- [ ] `SECRET_KEY` (>= 32 random chars), PostgreSQL owner/runtime passwords,
      Redis password; generate with documented `openssl rand` commands, never
      reuse local development secrets.
- [ ] Private Cloudflare R2 bucket `<staging-logs-bucket>` and bucket-scoped
      S3 API token (Access Key ID/Secret Access Key), plus endpoint account ID
      ([S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md)).
- [ ] Host GitHub App PEM at `GITHUB_APP_PRIVATE_KEY_FILE` (default
      `/etc/cifi/github_app.pem`, owned by `10001:10001`, mode `0400` on
      standard Linux rootful Docker; mapped host uid/gid under
      rootless/userns-remap; outside repo).
- [ ] Optional `METRICS_BEARER_TOKEN` if metrics are enabled.

### Infrastructure and repository administration

- [ ] Approved Oracle Cloud Always Free Ampere A1 ARM64 host (2 OCPU/12 GB
      target, subject to eligibility/capacity) with SSH access, Docker Engine +
      Compose v2, and outbound HTTPS to `api.github.com`, GitHub OAuth, R2
      endpoint and Let's Encrypt.
- [ ] DuckDNS hostname `https://<staging-subdomain>.duckdns.org` pointing at
      the VM public IP, and host-installed Caddy with Let's Encrypt
      certificates; HTTP -> HTTPS redirect; HSTS; public `/metrics` denial;
      only ports 80/443 public, SSH restricted to owner IP.
- [x] Repository settings enabled (owner-reported 2026-12-27): Dependency
      graph, Dependabot alerts/security updates, secret scanning/push
      protection (where available), and `main` branch protection with PR
      review, the six required CI checks and force-push/deletion blocking.
      Dependency graph is independently corroborated (public
      `/dependency-graph/sbom` returns `200`; dependency-graph update runs
      succeeded); branch protection/required checks and other security toggles
      remain owner-reported only (unauthenticated API `401`).
- [ ] Independent verification and post-enablement PR CI: inspect repository
      settings with admin access, rerun a benign/Dependabot pull request and
      confirm the dependency-review step passes. Verify `/metrics` and health
      through Caddy after deployment.
- [x] Read-only PEM file-backed Compose secret mount implemented in
      `docker-compose.prod.yml` for `migrate`/`api`/`worker`/`beat` (uncommitted
      pending owner review); host ownership/mode contract documented
      (`10001:10001`, `0400`; Compose ignores `uid`/`gid`/`mode`).

## 5. Entry, verification and exit criteria

**Entry gate (all required before `up`):**

1. Owner approval recorded for bounded staging profile, budget, DuckDNS/Caddy
   hostname and synthetic-data policy; explicit approval to deploy recorded.
2. All required staging secrets prepared in the owner-controlled store; none
   committed, pasted into chat, or printed. Host file present at
   `GITHUB_APP_PRIVATE_KEY_FILE` before `up` (Compose requires the file even if
   GitHub App credentials are unused): real GitHub-generated PEM when the App is
   enabled, or a zero-byte empty placeholder file (owned `10001:10001`, mode
   `0400` on standard Linux rootful Docker; mapped host uid/gid for
   rootless/userns-remap; outside repo) when the App is intentionally disabled.
3. Oracle ARM64 host, DuckDNS DNS, Caddy/TLS/ingress ready; repository
   settings actions started or accepted.
4. A controlled GitHub test account/organization and synthetic repository are
   available.
5. A staging deployment approach is chosen: build natively on ARM64 from a
   reviewed commit (the current implementation changes remain uncommitted
   until owner review) and record the exact commit/image IDs
   (registry/signing/CD remain engineering work; see
   [CONTAINER_RELEASE_STRATEGY.md](CONTAINER_RELEASE_STRATEGY.md)).

**Verification gate:** execute
[STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md) on the
deployed staging host. At minimum: stack startup/migrations, HTTPS/headers,
OAuth login/logout, App install/sync/uninstall, signed webhook -> worker ->
report, real log download/redaction/storage, S3 validation if selected,
backup/restore drill, rollback, health/readiness, RBAC/CSRF/rate-limit checks,
and no secret leakage in logs/repo. Evidence is recorded with redacted
outputs; a command or configuration file alone is not verification.

**Exit gate:** all critical plan cases pass and are recorded, open defects are
either fixed with tests or explicitly accepted by the owner, and matrix rows
move only with that evidence. Historical local smoke or CI success does not
substitute for live staging evidence.

## 6. Rollback and teardown

- Rollback: stop traffic at the TLS proxy; redeploy the previous known-good
  commit/image; if a schema migration is not backwards compatible, restore the
  pre-deploy backup using [docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md)
  after validating it in a scratch database. Do not run untested downgrades.
- Teardown after the validation window (if requested): revoke/delete staging
  OAuth App and GitHub App credentials, revoke installations, remove webhook,
  delete staging DuckDNS record/token and host Caddy/TLS state, stop Compose
  and remove volumes, delete the private Cloudflare R2 staging bucket and
  revoke its API token only after confirming no evidence is needed, remove
  Oracle Always Free resources if no longer required, and rotate any exposed
  secret. Record the teardown in the owner decision record.

## 7. Explicit non-actions in this round

- No host/account/domain/certificate/bucket was created; no Oracle, DuckDNS,
  Cloudflare, GitHub or repository setting was modified.
- No paid service was purchased, no public deployment was performed.
- No real credentials were generated, requested, read or printed.
- No commit or push was performed; no Dockerfile, workflow, application
  business logic or dependency version was changed.
- The approved configuration/docs/test changes (`docker-compose.prod.yml`,
  `.env.example`, deployment/production docs and static tests) were made
  locally and remain uncommitted for owner review.
- No live ARM64, R2, GitHub or Caddy/TLS integration was executed or claimed.
