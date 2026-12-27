# Phase 23 — Production Readiness Initial Audit (Milestone 23.1)

| Field | Value |
|---|---|
| Milestone | **23.1 — Initial audit (Group A)** |
| Audit date | 2026-12-26 |
| Repository | `raghukanna77/CI-CD-failure-Investigation` (public) |
| Branch / HEAD | `main` at `8c4ae03` (`docs(ci): record final Phase 21 verification run`) |
| Scope mode | **Read-only audit**; only this document and `PRODUCTION_READINESS_MATRIX.md` were created |
| Decision gate | **Stop after Milestone 23.1 and await explicit owner approval before Group B** |

This audit is the starting point for Phase 23 — Production Readiness, External
Integrations & Release Validation. It verifies the current repository state
firsthand rather than relying on Phase 0–21 reports as proof. No source code,
dependency, migration, Dockerfile, workflow, secret/environment configuration,
infrastructure, deployment setting or Git commit/push was changed. The local
`.env` file was present and git-ignored; its values were not read or printed.

Companion row-level classification:
[PRODUCTION_READINESS_MATRIX.md](../../PRODUCTION_READINESS_MATRIX.md).

## 1. Repository state summary

| Check | Observed result |
|---|---|
| Working tree | Clean; `git status --short --branch` -> `## main...origin/main` |
| Local / remote alignment | Local `main` `8c4ae03`; remote `main` API commit SHA `8c4ae03577c927b75273b2f57f8ab1b311fecf24` |
| History | 24 commits; Conventional Commit subjects observed; no uncommitted changes before/after audit |
| Tracked files | 334 files |
| Secret-like tracked paths | Only `.env.example` and `frontend/.env.example`; local `.env`, `backend/.venv`, `frontend/node_modules`, `frontend/dist` confirmed git-ignored |
| License | No `LICENSE` file; remote GitHub API reports `license: null` (owner decision) |
| Open pull requests | 13 open Dependabot PRs, none merged or auto-merged |
| Remote CI on HEAD | Run `51984333234` on `8c4ae03` completed `success`; jobs: Backend checks, Container build and scan, Frontend checks, Playwright E2E, Security scans, Workflow lint — all `success` |
| Branch protection | Public protection endpoint returned `401`; not verifiable/configured with local unauthenticated tooling |
| Local services | Docker Compose v2.39.2-desktop.1; local `cifi-postgres` (`postgres:16-alpine`) and `cifi-redis` (`redis:7-alpine`) healthy on loopback only |
| GitHub CLI | `gh` not installed locally; remote GitHub metadata obtained via unauthenticated public REST API |

This is a clean, pushed repository with green observed remote CI on the exact
current HEAD. The remaining production concerns are live external validation,
repository-admin settings, infrastructure, operational hardening and owner
decisions — not broken local build/test state.

## 2. Architecture summary

The delivered system is a modular monolith HTTP API plus a separate background
worker and a single-page frontend:

- **Frontend (`frontend/`):** React 19 + TypeScript + Vite SPA served by
  nginx-unprivileged in production, with SPA fallback, `/api` and `/health`
  proxying, restrictive CSP/security headers, `/metrics` blocked at nginx and a
  1 MB request-body cap. Auth/session cookie is `HttpOnly`/`SameSite=Lax`; CSRF
  token is kept in module memory only; untrusted content is rendered as text.
  Pages cover login, repositories, repository runs, run detail/report/logs,
  GitHub integration and members.
- **API (`backend/app/`):** FastAPI modular monolith with routers for auth,
  organizations/members/repositories, GitHub App installations, GitHub
  webhooks, workflow runs/jobs/logs, investigations/status and
  health/readiness/metrics. Cross-cutting pure-ASGI middleware handles request
  IDs, structured redacted logging, security headers, CORS, rate limiting,
  CSRF and body limits. Pydantic settings validate configuration and reject
  weak/missing production values.
- **Persistence:** PostgreSQL 16 via SQLAlchemy 2.0 and Alembic (21 tables, 6
  revisions, head `8b6f4c2a91d3`). Server-side hashed sessions, OAuth state,
  encrypted GitHub tokens, organizations/memberships, GitHub installations and
  repositories, workflow runs/jobs/steps/logs, webhook deliveries,
  investigation jobs/reports/classifications/comparisons/evidence/hypotheses
  and append-only audit logs. Tenant-scoped repositories and role checks
  (`owner`/`admin`/`developer`/`viewer`) enforce RBAC and existence hiding.
- **Deterministic investigation pipeline:** redacted log retrieval/normalization
  and parsing -> deterministic failure classification -> bounded historical
  comparison -> evidence items -> deterministic root-cause hypotheses ->
  persisted report. The backend has **no LLM dependency**; the deterministic
  engine is authoritative and works without any LLM credentials.
- **Background orchestration:** Celery 5.7 with Redis 7 as broker only;
  PostgreSQL `investigation_jobs` is the source of truth. Supports webhook
  auto-enqueue for failed monitored runs, durable queued state, bounded
  retries, stale-job recovery, idempotent duplicate handling and scheduled
  expired-log purge. Inline mode remains a development/manual fallback and is
  rejected in production.
- **Integrations and storage:** GitHub OAuth login, GitHub App RS256 JWT and
  cached short-lived installation tokens, GitHub HMAC webhook verification,
  pull-based run/job sync, and local-filesystem or S3-compatible log storage
  with size/line/retention limits. Raw logs are redacted in memory and never
  stored in PostgreSQL; only redacted artifacts and metadata are persisted.
- **Security/operations:** per-IP Redis-backed rate limiting with bounded
  in-process fallback, CSRF protection, security headers, append-only audit
  events, structured logs with request/task correlation, bounded Prometheus
  metrics with production bearer-token protection, least-privilege runtime DB
  role (`cifi_app`) with audit-log update/delete/truncate revoked.
- **Deployment and CI:** hardened single-host `docker-compose.prod.yml`
  reference (internal PostgreSQL/Redis, one-shot `migrate` + `db-init`,
  hardened api/worker/beat/frontend, only frontend published on
  `127.0.0.1:8080` behind an external TLS proxy that is **not provisioned**).
  GitHub Actions CI runs six jobs on push/PR/weekly/manual with read-only
  token, SHA-pinned Actions, digest-pinned scanners, Gitleaks, Semgrep, Bandit,
  pip-audit, npm audit, Trivy image scans + CycloneDX SBOM artifacts, backend/
  frontend tests and Playwright E2E. Registry publishing, signing,
  attestation, digest pinning of app/service images, automated CD and
  branch-protection enforcement remain planned.

Boundaries and gaps are detailed in the matrix and sections below. The
reference deployment is single-host; there is no public host, DNS, TLS
certificate, external WAF, managed datastore, secret manager, centralized
observability platform, registry or CD pipeline in place.

## 3. Phase 0–21 implementation verification

Method: inspected tracked code/configuration/tests/docs directly; reran local
read-only quality/test gates; observed remote GitHub metadata, open PRs and CI
on current HEAD. Historical Phase 0–21 evidence was cross-checked, not copied
as proof. Live external GitHub/S3/public-host flows remain unverified because
no credentials/infrastructure are available.

| Phase | Scope | Audit classification | Current audit evidence and limits |
|---|---|---|---|
| 0 | Repository and environment audit | VERIFIED COMPLETE | Repo/remote/git state inspected; independent repo and local stack confirmed; parent-home `.gitignore` approval remains an owner decision |
| 1 | Backend foundation | VERIFIED COMPLETE | FastAPI app/config/health structure inspected; ruff/mypy pass; backend tests pass |
| 2 | Database design and migrations | VERIFIED COMPLETE | 21 tables/6 revisions inspected; `alembic check` no drift; DB integration tests passed |
| 3 | Authentication and authorization | IMPLEMENTED — LIVE VERIFICATION PENDING | Session/CSRF/RBAC/tenancy code and tests verified; OAuth login is tested with fake transports and seeded sessions, not live GitHub credentials |
| 4 | GitHub App integration | IMPLEMENTED — LIVE VERIFICATION PENDING | JWT/token/cache/retry/install callback/RBAC/sync code and fake-transport tests verified; no real GitHub App installed |
| 5 | Webhook ingestion | IMPLEMENTED — LIVE VERIFICATION PENDING | HMAC/idempotency/payload/rollback handlers and fake-payload tests verified; no live GitHub delivery |
| 6 | Workflow/log retrieval, storage and redaction | IMPLEMENTED — LIVE VERIFICATION PENDING | Retrieval, redaction, local storage and S3 adapter inspected/tested; live GitHub logs and real S3/MinIO not exercised |
| 7 | Log normalization and parsing | VERIFIED COMPLETE | Parser and bounded parsing tests pass; Playwright log-analysis flow covered by green remote CI |
| 8 | Failure classification | VERIFIED COMPLETE | Classification engine/tests/report schema inspected; backend and E2E CI jobs pass on HEAD |
| 9 | Historical comparison | VERIFIED COMPLETE | Comparison engine/persistence/API/E2E tests verified in code and green suite |
| 10 | Evidence and root-cause hypotheses | VERIFIED COMPLETE | Evidence/hypothesis models/services/tests and report rendering verified |
| 11 | Investigation orchestration | VERIFIED COMPLETE | Celery/Redis/PostgreSQL job design and recovery/purge tests verified; CI Playwright E2E uses a real Celery worker; local Redis/Postgres healthy |
| 12 | Frontend application and CSRF | VERIFIED COMPLETE | All pages/components inspected; typecheck/lint clean; 12 Vitest tests pass; 4 Playwright specs present and remote E2E job green |
| 13 | API design and documentation | VERIFIED COMPLETE | 30 OpenAPI paths in committed snapshot; drift/safety tests pass in backend suite; production docs disabled by default |
| 14 | Testing and quality engineering | VERIFIED COMPLETE | Local backend 562 passed; frontend 12 passed; remote CI runs full backend/frontend/security/container/E2E checks successfully on HEAD; local Playwright/E2E runner not re-executed in this audit |
| 15 | Security hardening | VERIFIED COMPLETE | Rate limiting, CSRF, audit logging, redaction and runtime-role SQL inspected/tests pass; residual audit retention/tenant quotas tracked separately |
| 16 | Observability and reliability | VERIFIED COMPLETE | Structured logs/metrics/request-task correlation code and tests pass; centralized shipping/tracing/alerting and worker metrics are tracked gaps |
| 17 | Dockerization and deployment | IMPLEMENTED — LIVE VERIFICATION PENDING | Dockerfiles/Compose/nginx/init SQL inspected and config tests pass; images built/scanned in green CI; historical Phase 19 local smoke was not re-executed in 23.1; no target-host deployment |
| 18 | CI/CD | VERIFIED COMPLETE | Workflow/config inspected; remote run `51984333234` on HEAD all six jobs `success`; automated CD is planned and tracked separately |
| 19 | Final integration and validation | IMPLEMENTED — LIVE VERIFICATION PENDING | Current audit reproduced local backend/frontend checks and observed remote CI; full production Compose smoke/browser/scan tools and live external flows are pending staging/target validation |
| 20 | Documentation and repository quality | VERIFIED COMPLETE | Docs quality tests (including link/fence checks) pass inside the 562-test suite; contributor/security/editor files present |
| 21 | Git and GitHub management | VERIFIED COMPLETE | Local/remote aligned, clean tree, public metadata and 13 open PRs observed, Gitleaks full-history scan configured in CI and green on HEAD; license remains an owner decision |

## 4. Test and quality evidence actually run in this audit

Local commands were run against the current clean HEAD (2026-12-26) without
modifying tracked source/config files. The backend test run sourced the local
`.env` without printing it and derived `TEST_DATABASE_URL` to the local
`cifi_test` database.

```text
Repository / remote
  git status --short --branch                 ## main...origin/main (clean)
  git rev-list --count HEAD                   24 commits
  git ls-files | wc -l                        334 tracked files
  remote main SHA                             matches 8c4ae03
  remote workflow run 51984333234             completed success; all 6 jobs success
  open pull requests (public API)             13 (Dependabot)
  branch protection endpoint                  401 (admin access unavailable)

Backend (from backend/)
  uv 0.13.9 / Python 3.13.16
  uv run ruff format --check app tests scripts    145 files already formatted
  uv run ruff check app tests scripts             All checks passed!
  uv run mypy app                                 Success: no issues found in 94 source files
  uv run alembic check                            No new upgrade operations detected.
  uv run pytest -o addopts="" -q                  562 passed, 1 warning in 35.60s
                                                  warning: known Starlette/httpx deprecation

Frontend (from frontend/)
  node v24.13.1 / npm 11.8.0
  npm run typecheck                               clean (app + E2E tsconfig)
  npm run lint                                    clean
  npm test                                        3 files, 12 tests passed
  npm run build                                   not rerun in 23.1; typecheck/lint/CI build green
  npm audit --audit-level=high                    found 0 vulnerabilities

Local environment
  docker compose version                          v2.39.2-desktop.1
  cifi-postgres / cifi-redis                      Up healthy, loopback ports only
```

Not rerun locally during this audit: Playwright browser E2E, local
Gitleaks/Semgrep/Bandit/pip-audit/Trivy/actionlint commands (binaries not
installed locally), Docker image build/SBOM generation and the production
Compose smoke. Those checks are covered by the observed successful remote CI
run `51984333234` on the same HEAD and by existing tests; historical Phase 19/21
local evidence is recorded in
[DEVELOPMENT_PROGRESS.md](../../DEVELOPMENT_PROGRESS.md) but is not claimed as
re-executed here.

## 5. External integrations status and exact owner actions

No live external credentials are stored in the repository, and real secrets
must not be pasted into chat, committed or written into docs/CI logs. Owner
actions below use placeholders only; values should be placed in the owner's
secret store or a `0600` `.env.production` on the target host.

| Integration | Code / local status | Missing external dependency | Exact owner action and verification |
|---|---|---|---|
| GitHub OAuth App (login) | Implemented; fake-transport tests and seeded-session E2E pass; live login pending | OAuth App client ID/secret and public HTTPS callback | In GitHub Settings -> Developer settings -> OAuth Apps, create/authorize app with homepage `https://<host>` and callback `https://<host>/api/v1/auth/github/callback`; set `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`, `GITHUB_OAUTH_REDIRECT_URI`, `FRONTEND_URL`, `SECRET_KEY` in the owner-controlled production env/secret store; verify login/callback/logout on staging |
| GitHub App (install/sync/logs) | Implemented; JWT/token/install/sync tests pass with fakes; live install pending | App ID, slug, private key, installation permissions/events, public setup/webhook URLs | Create a GitHub App with read-only actions/metadata access; set setup URL `https://<host>/api/v1/github/install/callback` and webhook URL `https://<host>/api/v1/webhooks/github`; subscribe to `installation`, `installation_repositories`, `workflow_run`, `workflow_job`; put `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY_PATH` (preferred mounted PEM) and `GITHUB_WEBHOOK_SECRET` in owner-controlled secret storage; install on a controlled test account/repo and verify link/sync/unlink |
| GitHub webhooks | Implemented; HMAC/idempotency/handler tests pass; no live delivery | Matching webhook secret and reachable HTTPS endpoint | Use the App webhook settings above; send GitHub test deliveries for `ping` and workflow events; verify valid delivery recorded/processed, bad signature rejected, duplicate delivery idempotent, and logs contain no secret/signature |
| S3-compatible log storage | Local backend tested; S3 adapter exists/tested with fake client; live bucket pending | Real bucket/MinIO/S3 credentials, region/endpoint, optional KMS/SSE policy | Provision a non-production/test bucket; install is already included via optional `s3` extra; set `LOG_STORAGE_BACKEND=s3`, `LOG_S3_BUCKET`, `LOG_S3_PREFIX`, `LOG_S3_REGION`, `LOG_S3_ENDPOINT_URL` (if non-AWS), `LOG_S3_ACCESS_KEY_ID`, `LOG_S3_SECRET_ACCESS_KEY`, `LOG_S3_USE_SSL`, `LOG_S3_SERVER_SIDE_ENCRYPTION`; fetch/read/delete/purge a test log and verify DB stores metadata only |
| Public host / DNS / TLS / reverse proxy / WAF | Reference nginx/Compose config only; loopback `127.0.0.1:8080`; no public endpoint | Approved host, domain, TLS certificate/automation, proxy/ingress and WAF/DDoS controls | Provision approved staging/target host, point DNS, terminate TLS at external proxy, forward to `127.0.0.1:8080`, add HSTS and deny `/metrics` publicly; verify HTTPS, security headers, health/readiness, OAuth callback and webhook reachability |
| Registry, signing/attestation and CD | CI builds/scans/SBOM only; no registry push/signing/CD | Registry namespace/credentials or OIDC trust, signing keys/keyless config, deployment target/access and approval policy | After owner decision, configure protected-branch publish to registry with immutable digests, image signing/attestation, SBOM retention and environment-approved staging->production CD with rollback; verify signature/SBOM and deploy same digest |
| Branch protection / GitHub security settings | Six CI checks green; protection API `401`; Dependabot PRs open | Repository-admin token/UI access | In repository Settings/Branches protect `main` with required PR review and required checks `Workflow lint`, `Backend checks`, `Frontend checks`, `Security scans`, `Container build and scan`, `Playwright E2E`; block force push/deletion. Enable Dependabot alerts/security updates, secret scanning and push protection; add CodeQL/dependency-review after approval; verify protection API/UI and blocked direct push |
| Secret manager / backups / observability / optional LLM | Environment-file and manual runbook baseline; no integrations built | Owner-selected provider endpoints/credentials, retention/RPO/RTO policy and (if opted in) LLM provider key | Decide providers and policy; provision credentials outside chat; engineer integrations in approved groups; verify runtime secret rotation, encrypted offsite restore drill, centralized logs/metrics/traces/alerts, and (only if approved) evidence-only LLM explanation with deterministic fallback |
| License / dependency PRs / deployment approval | No license; 13 Dependabot PRs open; no public deployment or paid services | Owner decisions | Owner selects license, triages/merges Dependabot PRs after compatibility review, approves public deployment/paid scope, approves parent-home `.gitignore` edit, and authorizes Phase 23 groups/commits/pushes individually |

Exact secret/environment variable names (values never requested in chat):
`SECRET_KEY` (>=32 random chars, e.g. `openssl rand -hex 32`),
`POSTGRES_PASSWORD`, `APP_DB_USER`, `APP_DB_PASSWORD` (e.g.
`openssl rand -hex 24`), `REDIS_PASSWORD` (`openssl rand -hex 16`),
`GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`,
`GITHUB_OAUTH_REDIRECT_URI`, `FRONTEND_URL`, `GITHUB_APP_ID`,
`GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY` or
`GITHUB_APP_PRIVATE_KEY_PATH`, `GITHUB_WEBHOOK_SECRET`,
`LOG_S3_*` values, `METRICS_BEARER_TOKEN` (only if metrics enabled) and
`RATE_LIMIT_TRUSTED_PROXY_HOPS` (set to match the exact trusted proxy chain —
Compose sets `1` for bundled nginx; add a hop only for an additional trusted
TLS proxy).

Owner-side deployment/verification commands after values are provisioned (run
by the owner/operator in their own environment, not with values pasted into
chat or committed):

```bash
# In the repository root on the approved host, with owner-controlled secrets
cp .env.example .env.production
chmod 600 .env.production
# Fill .env.production via owner editor/secret manager; never commit it.
docker compose --env-file .env.production -f docker-compose.prod.yml config >/dev/null
docker compose --env-file .env.production -f docker-compose.prod.yml build
docker compose --env-file .env.production -f docker-compose.prod.yml up -d
docker compose --env-file .env.production -f docker-compose.prod.yml ps
curl -fsS http://127.0.0.1:8080/health
curl -fsS http://127.0.0.1:8080/health/ready
```

Branch-protection command example (requires admin `gh` auth on owner side;
see [docs/ci-cd/README.md](../ci-cd/README.md) for the full JSON payload):

```bash
gh api --method PUT \
  repos/raghukanna77/CI-CD-failure-Investigation/branches/main/protection \
  --input protection.json
```

## 6. Missing engineering work

These are not missing product core; the deterministic engine and supported
API/UI paths are implemented and tested. They are release-hardening and
operability items that require code/config work or decisions:

1. **Optional LLM explanation adapter** — not built; optional only. If approved,
   it must consume existing redacted evidence and must never change
   deterministic classification/hypotheses; deterministic output remains the
   fallback.
2. **Per-tenant task quotas** — rate limits are per-IP only; no tenant-scoped
   queue/task quota. Needs design and abuse policy.
3. **Audit retention and owner-role separation** — no automated audit
   retention/purge; migration/owner role still owns `audit_logs`. Needs
   retention policy, job and owner-credential separation or audit triggers.
4. **Centralized observability** — no log shipping/retention, OpenTelemetry/
   Sentry integration, worker HTTP metrics, dashboards or alerting. App-level
   structured logs/metrics are present; platform integration is absent.
5. **External `/metrics` ingress restriction** — nginx blocks it and API token
   protection exists, but the external ingress must be configured and verified.
6. **Stateful PostgreSQL/Redis hardening and datastore TLS** — official images
   on internal network with password; container capability/read-only hardening,
   PostgreSQL TLS, Redis TLS/ACLs and resource bounds are not implemented.
7. **Secret manager integration and rotation automation** — baseline is a host
   `0600` `.env.production`; no runtime secret manager injection/rotation.
8. **Application/service base-image digest pinning** — Dockerfiles/Compose use
   version tags; only CI Actions/scanners are digest/SHA pinned.
9. **Registry publishing, image signing/attestation and SBOM attestation** —
   CI builds/scans and uploads SBOM artifacts, but does not push/sign/attest.
10. **Automated CD with approvals and rollback** — manual Compose deployment
    only; no staging-first promotion/rollback workflow.
11. **Encrypted offsite backup automation and scheduled restore drills** —
    manual runbook only; no encrypted offsite automation or recurring drill.
12. **CodeQL/SARIF and dependency-review PR gate** — not in the workflow yet
    (Gitleaks/Semgrep/Bandit/pip-audit/npm audit/Trivy are present).
13. **Coverage measurement/enforcement** — pytest-cov is installed but CI has
    no coverage report/threshold gate.
14. **Multi-host/autoscaling/orchestration manifests** — single-host Compose
    reference; local log storage is single-host and Beat must remain singleton.
    Decide whether target requires multi-host; if so add manifests, S3 live
    validation, capacity testing and failover design.
15. **Live authenticated E2E on deployed staging** — isolated-stack Playwright
    suite is verified in CI, but the full authenticated journey with real
    GitHub and on the deployed Compose stack is pending.
16. **Container image build/SBOM/Trivy and local security-scan re-execution** —
    not run locally in 23.1 due to absent binaries; remote CI verifies them on
    HEAD. Target/staging artifacts still need retention/verification policy.

## 7. External blockers

- **GitHub credentials and public callback/webhook endpoint:** no live OAuth
  App, GitHub App private key, webhook secret or HTTPS staging URL is
  available; therefore live OAuth login, installation linking/sync, webhook
  delivery -> durable job -> worker -> report, and real GitHub log download
  remain unverified.
- **Object storage:** no real S3/MinIO bucket, credentials, region, endpoint or
  encryption policy exists; only fake-client S3 adapter tests have run.
- **Infrastructure:** no public host/DNS/TLS certificate/reverse proxy/WAF,
  no staging environment, no managed/offsite storage, no secret manager and no
  observability platform credentials.
- **Registry/signing/CD:** no approved registry namespace, OIDC/keyless or
  signing key setup, or deployment target access.
- **Repository admin access:** branch protection API returns `401`; Dependabot
  alerts/security updates, secret scanning/push protection, CodeQL and
  required-check enforcement cannot be verified/changed without owner/admin
  access. `gh` CLI is also absent locally.
- **Owner decisions:** license, 13 Dependabot PR merges, public deployment and
  paid-services approval, parent-home `.gitignore` edit, and optional external/
  LLM scope.
- **Tools/credentials intentionally not requested in chat:** real secret values
  must be provisioned by the owner in their controlled environment; this audit
  only names the required variables and actions.

## 8. Owner decisions required

| Decision | Current state / context | Recommended default | Impact if deferred |
|---|---|---|---|
| License selection | No `LICENSE`; remote API `license: null`; README says all rights reserved | Owner selects an explicit license (e.g. MIT/Apache-2.0) or documents proprietary terms | Public release/contribution/legal terms remain ambiguous |
| Dependabot PR triage | 13 open PRs including major-version upgrades (Python 3.15, Node 26, PostgreSQL 19, Redis 8, TypeScript 7, jsdom 31, mypy 2.5, pytest-cov 7, uv 0.14, nginx 1.31, cryptography 51, redis client 8.2) | Triage/approve PRs one group at a time; validate majors in coordinated branches and merge only with green CI; no auto-merge | Dependency/security debt ages; image/runtime updates blocked |
| Public deployment and paid services approval | Phase 23 prohibits paid infrastructure/public deployment without approval; only loopback local stack exists | Approve a bounded staging environment and paid-service budget before provisioning any host/registry/observability service | Groups B/D/E cannot perform live validation or public smoke |
| Branch protection and GitHub security settings | Protection API `401`; six CI checks defined and green; repo security features not configured by code | Owner/admin enables protection with six required checks, PR review, no force push/delete, and enables Dependabot alerts/security updates, secret scanning/push protection | Green CI is advisory only; direct pushes/bypass and secret exposure risks remain |
| Registry/signing/CD target and approval gates | No registry/signing/CD; docs describe planned approach | Choose approved registry, signing method (OIDC preferred), staging-first CD with environment approvals and rollback | Cannot deliver reproducible, verifiable automated releases |
| Secret manager/backup/observability providers | Baseline is `0600` env file + manual runbook + local logs; no platform integrations | Choose providers or explicitly accept/document single-host baseline and residual risk before production | Secrets stay in host file; no offsite recovery or centralized alerting |
| Optional LLM explanation adapter | Not built; deterministic engine fully functional without LLM; Phase 23 rules allow optional LLM only to explain existing evidence | Default is **not required**; if desired, approve scope/provider after deterministic core release gates, with no verdict changes and fail-safe fallback | No impact on deterministic core; optional feature remains unbuilt |
| Parent home-directory `.gitignore` edit | Parent directory is itself a git repo; project is nested; Phase 0 recommends ignoring it | Approve adding `ci-failure-investigator/` to `~/.gitignore` | Risk of accidentally staging project files from parent repo |
| External/active security testing (e.g. Strix/DAST) and security-testing skill | Not installed/run; requires Docker, LLM key and explicit approval | Decide after internal validation; if approved, scope to isolated staging and triage findings | No active external assessment evidence; baseline CI scans still cover static/container/secret checks |
| Approval to commit/push Milestone 23.1 docs and proceed to Group B | Two audit docs are new/untracked; no commit/push performed | Review and explicitly approve docs, then authorize Group B separately when GitHub credentials/staging URL are available | Work remains uncommitted and external validation cannot start |

## 9. Recommended milestone and group order

Phase 23 groups must not silently cross gates requiring owner decisions or
external dependencies. Recommended order after this Milestone 23.1 approval:

| Order | Milestone / group | Scope | Entry dependencies | Exit evidence |
|---|---|---|---|---|
| 1 | **23.1 Group A — Initial audit** (complete now) | Read-only repository/architecture/Phase 0–21 verification and readiness matrix | None | This document + `PRODUCTION_READINESS_MATRIX.md`; **stop for owner approval** |
| 2 | **23.2 Group B — GitHub auth, webhooks and storage** | Live OAuth login, GitHub App install/sync/token, signed webhook delivery -> durable worker -> report, real log retrieval, S3/MinIO validation; fix any defects found with tests/docs | Approval + owner-provided OAuth/App/webhook credentials, staging HTTPS URL, S3 bucket/credentials | Live staging verification records, updated tests/docs, no secret leakage, matrix rows transitioned appropriately |
| 3 | **23.3 Group C — CI/CD, container hardening and repository settings** | Branch protection/required checks, Dependabot/security settings, CodeQL/dependency-review, digest pinning, registry publish/signing/attestation, CD with approvals/rollback; Dependabot triage | Owner repo-admin access, registry/signing/CD decisions and credentials; some work can run in parallel with B where independent, with explicit approval | Protection API confirmed, hardened/pinned images, signed artifacts, staging-first CD/rollback evidence, dependency PR decisions |
| 4 | **23.4 Group D — Infrastructure, recovery and deployment** | Target/staging host, DNS/TLS/ingress/WAF, `/metrics` ingress block, secret manager integration, stateful Postgres/Redis hardening/TLS/ACLs, encrypted offsite backups + restore drill, multi-host decision/manifests if required | Owner infrastructure/budget/deployment approval, provider credentials/certificates, secret manager/backup choices | Deployed staging with verified TLS/headers/health, secret injection/rotation, restore drill within RPO/RTO, hardened datastores |
| 5 | **23.5 Group E — E2E, security and observability** | Full authenticated deployed E2E with real GitHub, security verification/assessment (if approved), centralized logs/metrics/tracing/alerting/worker metrics, audit retention/owner separation, per-tenant quotas, coverage gates | Groups B–D live environment and observability platform/credentials; explicit approval for any active security testing | Deployed E2E evidence, scan/security results triaged, dashboards/alerts verified, retention/quotas enforced |
| 6 | **23.6 Group F — Release documentation and recommendation** | Finalize release notes/runbooks/incident docs/versioning/license, verify evidence, update matrix, issue final recommendation | Successful Groups B–E outcomes and owner approvals | Final Phase 23 recommendation: `RELEASE READY`, `RELEASE CANDIDATE — EXTERNAL VALIDATION PENDING`, or `NOT RELEASE READY` with exact evidence |

## 10. Preliminary Milestone 23.1 assessment

**Preliminary Milestone 23.1 assessment: NOT RELEASE READY** (provisional; this
is not the final Phase 23 recommendation, which belongs to Group F after
Groups B–E). The deterministic product core, security baseline, tests, remote
CI and single-host Compose reference are implemented and verified as far as
local/CI evidence allows, but production release is blocked by unverified live
external integrations (GitHub OAuth/App/webhook/logs, real S3, public
TLS/ingress), unconfigured repository-admin controls (branch protection and
security settings), missing release-hardening engineering (secret manager,
encrypted offsite backups, datastore TLS/ACLs, centralized observability/
alerting, registry signing/digest pinning/CD, audit retention/quotas,
CodeQL/dependency-review), and pending owner decisions (license, Dependabot
PRs, public/paid deployment approval). Milestone 23.1 ends here pending
explicit approval to commit/push these documents and proceed to later groups.

## 11. Post-audit credential-independent hardening addendum

After the Milestone 23.1 audit was committed and pushed, the repository owner
approved continuing (`continue`) without supplying live GitHub/S3/public-host
credentials. The following credential-independent hardening was completed and
verified locally; live external validation (Group B) remains blocked pending
owner-provisioned credentials and a staging HTTPS origin. No live external
claims are made.

| Change | Files | Verification |
|---|---|---|
| Pin all application/service base images to immutable digests | `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `docker-compose.prod.yml`, `.github/workflows/ci.yml` | Static tests pass; both production images built locally from the pinned digests; actionlint passes |
| Add PR-only dependency review and CodeQL analysis workflow | `.github/workflows/ci.yml`, `.github/workflows/codeql.yml` | Pinned Actions, least-privilege permissions and PR-only gating guarded by updated `test_ci_config.py`; actionlint passes; remote CodeQL run `51989046835` on `99d9ad6` succeeded for both `Analyze (python)` and `Analyze (javascript-typescript)`; dependency review is skipped on push as intended, ran on recent Dependabot pull-request runs (e.g. CI run `51989367794`) and failed because the public repository page reports **Dependency graph is disabled** |
| Harden stateful PostgreSQL and Redis containers | `docker-compose.prod.yml` | `read_only`, tmpfs, `cap_drop: ALL` + minimum `cap_add`, `no-new-privileges`; temporary-env Compose health smoke confirmed PostgreSQL accepting connections and Redis `PONG`, then torn down with `down -v`; static tests updated |

Local verification for this addendum: backend `ruff format --check` (145 files), `ruff check`, `mypy app` (94 files), and `pytest -o addopts="" -q` (**564 passed**, 1 known Starlette/httpx deprecation warning in 33.63s) all pass; frontend typecheck/lint, 12 Vitest tests and `npm audit --audit-level=high` (0 vulnerabilities) pass; actionlint passes for all workflow files; both production images built locally from the pinned digests; `git diff --check` is clean.

The hardening changes were committed and pushed as `99d9ad6`, followed by the verification-record update as `ed028d5`. Remote verification on `99d9ad6`: CI run `51989046889` completed `success` for all six jobs (`Workflow lint`, `Backend checks`, `Frontend checks`, `Security scans`, `Container build and scan`, `Playwright E2E`), with the dependency-review step correctly skipped on push; CodeQL run `51989046835` completed `success` for both language analyses. On code-verification HEAD `ed028d5`, CI run `52059732849` and CodeQL run `52059732806` also completed `success` with all corresponding jobs green, and docs-only follow-up `292fece` passed CI run `52060133094` and CodeQL run `52060133098`. Dependency-review execution on pull requests was then observed on recent Dependabot runs and failed because GitHub's dependency graph feature is disabled for the repository (explicit public page message: **Dependency graph is disabled**; `/dependency-graph/sbom` returns `404`). This is a repository configuration blocker, not a workflow-syntax failure: the owner must enable Dependency graph before the PR gate can pass, and then rerun CI on a pull request.

Required follow-ups remain unchanged in `PRODUCTION_READINESS_MATRIX.md`
(live GitHub OAuth/App/webhooks/logs, real S3, public TLS/ingress/WAF, secret
manager, datastore TLS/ACLs, encrypted offsite backups, centralized
observability/alerting, audit retention/quotas, registry signing/CD, branch
protection/security settings, owner decisions and live staging E2E).
