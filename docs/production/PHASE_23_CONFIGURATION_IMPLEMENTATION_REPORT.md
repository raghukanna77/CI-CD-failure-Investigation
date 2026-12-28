# Phase 23 Configuration Implementation Report

**Date:** 2026-12-27
**Status:** **IMPLEMENTATION COMPLETE (UNCOMMITTED) — REVIEW REQUIRED**;
**NOT DEPLOYED**, **NOT COMMITTED**, **NOT PUSHED**. Runtime/ARM64/R2/live
integration validation was not executed in this environment.

> **Final pre-commit review follow-up (2026-12-27):** the subsequent second
> review added a narrow optional-PEM hardening fix (`github_private_key_pem`
> treats empty/whitespace PEM files as unconfigured so validation fails closed
> when `GITHUB_APP_ID` is set; missing/unreadable/invalid PEM content is also
> rejected with a clear `ValidationError` without echoing key content;
> `get_github_app_client` raises before reading the PEM when the App is
> disabled), added unit tests, and reconciled repository-security status across
> current-state docs (owner-reported settings vs independent evidence).
> A focused PEM-permission correction also removed the ignored Compose
> `mode: 0444` attributes from file-backed secrets: Compose ignores
> `uid`/`gid`/`mode` on file-backed secrets (observed warning from Compose
> v2.39.2), so host ownership/permissions are authoritative. The backend
> services run as verified uid/gid `10001:10001`; on standard Linux rootful
> Docker (no userns-remap) the host PEM is owned by `10001:10001` with mode
> `0400` in a `root:root` `0700` directory (rootless/userns-remap requires the
> mapped host uid/gid), and an empty zero-byte placeholder uses the same
> ownership/mode when the App is disabled. A Docker Desktop fixture probe
> confirmed the read-only mount and Compose warning, but Docker Desktop file
> sharing does not validate standard Linux host permission isolation. The
> implementation-round validation results below remain the record of that
> round; the re-run results, full diff and final verdict are in
> [PHASE_23_FINAL_PRECOMMIT_REVIEW.md](PHASE_23_FINAL_PRECOMMIT_REVIEW.md).

This report records the owner-approved Phase 23 configuration and
documentation changes for the ARM64 staging profile:
Oracle Cloud Always Free Ampere A1 (ARM64, 2 OCPU/12 GB target), ₹0/month, no
purchased domain, public portfolio demonstration with synthetic data only,
free DuckDNS hostname, host-installed Caddy + Let's Encrypt ingress, private
Cloudflare R2 log storage, and the existing Docker Compose architecture.

## 1. Baseline

- Repository: `ci-failure-investigator`; branch `main`.
- HEAD: `5ff53f78290a3804146831240084c9d2dcc3194c` (`5ff53f7`).
- Pre-existing uncommitted work before this round:
  - Modified: `PRODUCTION_READINESS_MATRIX.md`.
  - Untracked inside `docs/production/`: `BACKUP_AND_DISASTER_RECOVERY.md`,
    `CONTAINER_RELEASE_STRATEGY.md`, `DEPENDABOT_REVIEW.md`,
    `GITHUB_APP_SETUP.md`, `LICENSE_DECISION.md`,
    `OBSERVABILITY_READINESS.md`,
    `PHASE_23_STAGING_AND_INTEGRATION_REPORT.md`,
    `S3_STORAGE_SETUP.md`, `STAGING_DECISION.md`,
    `STAGING_INTEGRATION_TEST_PLAN.md`, `STAGING_SECRETS_CHECKLIST.md`.
  - These are Phase 23 read-only audit/documentation artifacts and were
    preserved. No live validation from that round was re-claimed here.
- No `.env`, `.env.production`, PEM file, or secret value was read, printed,
  generated, or committed. No placeholder private key was created.
- No commit, push, deployment, provisioning, DNS/TLS/R2/GitHub setup, or
  secret access was performed.

## 2. Files changed in this round

Modified tracked files:

| File | Change |
|---|---|
| `docker-compose.prod.yml` | Topology comments updated for host Caddy; `RATE_LIMIT_TRUSTED_PROXY_HOPS` `"1"` → `"2"` with rationale; R2 compatibility pass-through defaults in `x-backend-env`; top-level file-backed `github_app_private_key` Compose secret using `${GITHUB_APP_PRIVATE_KEY_FILE:-/etc/cifi/github_app.pem}`; read-only file-backed secret mount at `/run/secrets/github_app.pem` in `migrate`, `api`, `worker`, `beat` (Compose ignores `uid`/`gid`/`mode` for file-backed secrets; host ownership/mode are authoritative); `GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem` in `x-backend-env` and `migrate` environment. |
| `.env.example` | Production notes for proxy hops `2`, Caddy/`FRONTEND_PORT`, host PEM path `GITHUB_APP_PRIVATE_KEY_FILE` and container path `GITHUB_APP_PRIVATE_KEY_PATH`, and Cloudflare R2 profile (`LOG_S3_SERVER_SIDE_ENCRYPTION=false`, `AWS_REQUEST_CHECKSUM_CALCULATION=when_required`, `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required`, R2 endpoint/region placeholders). Local development default `RATE_LIMIT_TRUSTED_PROXY_HOPS=0` remains. |
| `backend/tests/unit/test_deployment_config.py` | Updated proxy-hop assertion to `"2"`; added service-section parser; new tests for the PEM Compose secret mount on exactly `migrate`/`api`/`worker`/`beat`, R2 pass-through defaults and `.env.example` R2 profile, app default `log_s3_server_side_encryption: bool = True`, and presence of all 15 required sections in the new ARM64 doc. |
| `backend/tests/unit/test_rate_limit.py` | Added `test_caddy_plus_nginx_chain_resolves_real_client_ip` covering Caddy + nginx two-hop client resolution with a spoofed left-most `X-Forwarded-For` entry (and demonstrating one hop would select `127.0.0.1`). |
| `docs/deployment/README.md` | Updated topology/owner decisions, Caddy + DuckDNS TLS/ingress design, proxy hops `2`, PEM Compose secret delivery, R2 profile, historical verification-record caveat. Preserved required phrases (`**Planned**`, `TLS terminates at an external reverse proxy`). |
| `docs/deployment/RUNBOOK.md` | Added host PEM/Compose secret and Caddy/DuckDNS/proxy-hop guidance, PEM rotation procedure, Caddy rollback/health checks, R2 log-storage note, `/metrics` denial at Caddy. |
| `docs/security/SECURITY_ARCHITECTURE.md` | Updated trusted proxy hops to `2` for the Caddy + nginx chain. |
| `docs/security/THREAT_MODEL.md` | Updated trusted proxy hop description to `2` for Caddy + nginx. |
| `PRODUCTION_READINESS_MATRIX.md` | Updated evidence/work pointers for the implemented configuration; statuses intentionally unchanged (no live validation executed); added follow-up note. Pre-existing content preserved. |

Pre-existing untracked Phase 23 docs updated to match the finalized owner
decisions and implemented configuration:

| File | Change |
|---|---|
| `docs/production/ARM64_STAGING_DEPLOYMENT.md` (new) | Created with all 15 required sections: architecture; owner-approved constraints; existing Compose services/network boundaries; ARM64 static compatibility evidence; ARM64 runtime verification limitations; trusted proxy-hop configuration; GitHub App PEM secret mounting; Caddy/DuckDNS plan; Cloudflare R2 configuration; Oracle VM prerequisites; host-only secrets/env contract; first ARM64 deployment procedure; validation checklist; backup/rollback/teardown; remaining blockers/approval gates. |
| `docs/production/S3_STORAGE_SETUP.md` | Documented the owner-selected private Cloudflare R2 profile, SSE-S3 incompatibility/automatic AES-256 at rest, botocore checksum `when_required`, placeholders, private-bucket/token checklist, and unverified status; preserved ordinary AWS S3/MinIO defaults and profile. |
| `docs/production/STAGING_DECISION.md` | Replaced pending owner decision section with the approved profile and updated topology, preconditions, non-actions, and teardown references. |
| `docs/production/STAGING_SECRETS_CHECKLIST.md` | Added host PEM/Compose secret contract, proxy hops `2`, R2 profile/checksum vars, Caddy/DuckDNS notes, and rotation/startup verification notes. |
| `docs/production/GITHUB_APP_SETUP.md` | Replaced the stale "no PEM mount" gap with the implemented read-only Compose secret contract and startup/absence implications. |
| `docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md` | Added a follow-up note clarifying the earlier audit round predates the finalized owner decisions/configuration and the NOT RELEASE READY verdict remains. |

Unchanged pre-existing untracked docs preserved as-is:
`BACKUP_AND_DISASTER_RECOVERY.md`, `CONTAINER_RELEASE_STRATEGY.md`,
`DEPENDABOT_REVIEW.md`, `LICENSE_DECISION.md`, `OBSERVABILITY_READINESS.md`,
`STAGING_INTEGRATION_TEST_PLAN.md`.

This report: `docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md`.

No Dockerfile, application business logic, dependency lock/version, migration,
workflow, or service/port/network/volume/startup/healthcheck/security hardening
definition was changed. No Compose `platform:` pin was added.

## 3. Trusted proxy-hop verification

- `docker-compose.prod.yml` sets `RATE_LIMIT_TRUSTED_PROXY_HOPS: "2"` in
  `x-backend-env`, inherited by `api`, `worker` and `beat`.
- `docker compose ... config` rendered `RATE_LIMIT_TRUSTED_PROXY_HOPS=2` for
  `api`, `worker` and `beat`.
- `.env.example` production notes and `docs/production/STAGING_SECRETS_CHECKLIST.md`
  document `2`; local development default remains `0`.
- `backend/app/security/client_ip.py` selects the Nth entry from the right of
  `X-Forwarded-For`; no source change was required.
- `test_caddy_plus_nginx_chain_resolves_real_client_ip` passed:
  `6.6.6.6, 203.0.113.44, 127.0.0.1` with `trusted_proxy_hops=2` resolves to
  `203.0.113.44` (spoofed left-most entry ignored); with `trusted_proxy_hops=1`
  it would resolve to `127.0.0.1` (Caddy's loopback peer).
- Note: frontend nginx overwrites `X-Forwarded-Proto` with `$scheme` on the
  loopback hop; code inspection found no application reliance on forwarded
  scheme for cookies/redirects/HSTS. Documented in the ARM64 plan.

## 4. GitHub App PEM Compose secret verification

- Top-level secret declaration:
  `file: ${GITHUB_APP_PRIVATE_KEY_FILE:-/etc/cifi/github_app.pem}`.
- Rendered config (with a temporary placeholder env file; no real secret
  values, and `/etc/cifi` does not exist locally):
  - `migrate`, `api`, `worker`, `beat`: each has one file-backed secret
    `github_app_private_key` mounted read-only at `/run/secrets/github_app.pem`
    with no Compose `uid`/`gid`/`mode` attributes. A later Docker Desktop
    fixture probe (final-review round) confirmed Compose emits
    `secrets 'uid', 'gid' and 'mode' are not supported, they will be ignored`
    for these file-backed mounts and that the mount is read-only. All four
    services run as uid/gid `10001:10001`; on standard Linux rootful Docker
    (no userns-remap) the host PEM must be owned by `10001:10001` with mode
    `0400` (directory `root:root` `0700`); rootless/userns-remap requires the
    mapped host uid/gid. See
    [ARM64_STAGING_DEPLOYMENT.md](ARM64_STAGING_DEPLOYMENT.md) section 7.
  - `postgres`, `redis`, `db-init`, `frontend`: no secrets declared/mounted.
  - `api`/`worker`/`beat` environment and `migrate` environment show
    `GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem`.
  - Top-level secret file resolved to `/etc/cifi/github_app.pem`.
- `docker compose v2.39.2-desktop.1 config` completed with exit code `0` even
  though the host secret source file does not exist locally, confirming config
  interpolation does not require the file. Docker's file-backed Compose secret
  behavior requires the host source file at container creation/`up` (not
  exercised during this implementation round; a later final-review Docker
  Desktop non-secret fixture probe confirmed read-only mounting and the
  ignored-`uid`/`gid`/`mode` warning, but not standard Linux host permission
  isolation — see
  [PHASE_23_FINAL_PRECOMMIT_REVIEW.md](PHASE_23_FINAL_PRECOMMIT_REVIEW.md)).
- Local development (`docker-compose.yml`) does not declare this secret and is
  unaffected. Compose startup implication when GitHub App is intentionally
  unused (host file or `GITHUB_APP_PRIVATE_KEY_FILE` target must still exist
  for `up`) is documented in the ARM64 plan, checklist, and GitHub App setup
  doc.
- Static test asserts mounts exist on exactly the four services and not on the
  others.

## 5. Cloudflare R2 / S3 compatibility verification

- `x-backend-env` passes through:
  - `LOG_S3_SERVER_SIDE_ENCRYPTION: ${LOG_S3_SERVER_SIDE_ENCRYPTION:-true}`
  - `AWS_REQUEST_CHECKSUM_CALCULATION: ${AWS_REQUEST_CHECKSUM_CALCULATION:-when_supported}`
  - `AWS_RESPONSE_CHECKSUM_VALIDATION: ${AWS_RESPONSE_CHECKSUM_VALIDATION:-when_supported}`
- Rendered Compose config:
  - With R2-profile placeholder values: `api`/`worker`/`beat` show
    `LOG_S3_SERVER_SIDE_ENCRYPTION=false`,
    `AWS_REQUEST_CHECKSUM_CALCULATION=when_required`,
    `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required`.
  - Without overrides: rendered defaults are `true`, `when_supported`,
    `when_supported`, preserving ordinary AWS S3/MinIO behavior.
- Application source default remains
  `log_s3_server_side_encryption: bool = True` in `backend/app/core/config.py`
  (asserted by static test); no adapter code change was made.
- `.env.example` documents the R2 profile with placeholder endpoint
  `https://<account-id>.r2.cloudflarestorage.com`, region `auto`, private
  bucket, and no real credentials.
- Live R2 put/get/delete/purge and checksum behavior were **not executed**; no
  bucket/token exists. R2 remains **IMPLEMENTED — LIVE VERIFICATION PENDING**.

## 6. Exact validation results

Environment: macOS arm64 host, `docker compose v2.39.2-desktop.1`,
`uv` backend virtualenv, pinned lockfile.

| Check | Command | Result |
|---|---|---|
| Compose interpolation/config (R2 profile env) | `APP_ENV_FILE=<tmp> docker compose --env-file <tmp> -f docker-compose.prod.yml config` | **Passed** (exit `0`, no stderr). Verified mounts, loopback `127.0.0.1:8080` frontend binding, no other published ports, proxy hops `2`, PEM env/path, R2 values. |
| Compose default AWS S3/MinIO profile | Same with minimal placeholder env (no R2 overrides) | **Passed**; rendered defaults `true` / `when_supported` / `when_supported`. |
| Missing host PEM during `config` | Same (host `/etc/cifi` absent) | **Passed** exit `0`; file not stat'ed by `config`. |
| Targeted backend tests | `uv run --frozen pytest tests/unit/test_deployment_config.py tests/unit/test_rate_limit.py tests/unit/test_log_storage.py -q` | **35 passed** (0 failed). |
| Full backend test suite | `uv run --frozen pytest` | **362 passed, 206 skipped**, 1 warning in 3.02s (206 skips are the suite's existing conditional/integration tests). |
| Targeted tests + docs quality | `uv run --frozen pytest tests/unit/test_deployment_config.py tests/unit/test_rate_limit.py tests/unit/test_log_storage.py tests/unit/test_repo_docs_quality.py` | **38 passed** (35 targeted + 3 docs quality). |
| Ruff (CI scope) | `uv run --frozen ruff check app tests scripts` | **Passed**. |
| Ruff format (CI scope) | `uv run --frozen ruff format --check app tests scripts` | **Passed** (`145 files already formatted`). |
| Mypy | `uv run --frozen mypy app` | **Passed** (`Success: no issues found in 94 source files`). |
| Frontend typecheck | `npm run typecheck` (in `frontend/`) | **Passed** (no errors; only npm `allow-scripts` warning). |
| Frontend lint | `npm run lint` (in `frontend/`) | **Passed** (no errors; only npm `allow-scripts` warning). |
| Frontend tests | `npm test` (in `frontend/`) | **Passed** — 3 test files, 12 tests passed (`vitest run`). |
| `git diff --check` | `git diff --check` | **Passed** (no whitespace errors; output empty). |
| Secret-pattern scan | `grep` for PEM private-key headers across working tree (excluding `.git`, `.venv`, `node_modules`, caches) | Only the existing redaction regex in `backend/app/security/redaction.py` and compiled caches matched; no PEM file/key content in changed/added files. |

Notes on lint/format:

- `uv run --frozen ruff check .` includes pre-existing untouched Alembic
  migrations and reports 109 pre-existing errors in
  `backend/alembic/versions/*.py` (98 in
  `35845be52e60_add_core_domain_schema.py`, 5 each in
  `d7adce4e5962_add_auth_sessions_and_oauth_state.py` and
  `d72dbc5f7c30_add_github_app_linking_columns.py`, 1 in
  `8b6f4c2a91d3_add_investigation_failure_count.py`). These files were not
  touched; the repository CI scope is `app tests scripts`, which passes.
- Changed tests pass `ruff check` and `ruff format --check` specifically.
- Stale-reference grep found `RATE_LIMIT_TRUSTED_PROXY_HOPS=1` only in historical
  records (`CHANGELOG.md` lines 371, `DEVELOPMENT_PROGRESS.md` lines 1473 and
  2027). Those are historical logs and were intentionally left unchanged.

## 7. Unexecuted tests / unverified behavior

Not executed in this environment (must not be claimed as validated):

- `docker compose up`/container creation/startup with the new Compose secret
  and config (Docker daemon unavailable during the implementation round:
  `Cannot connect to the Docker daemon at unix:///Users/kannansivakumar/.docker/run/docker.sock`).
  A later final-review round ran a bounded Docker Desktop non-secret fixture
  probe on macOS; it does not validate standard Linux host uid/gid isolation,
  ARM64 or a real GitHub App.
- Native ARM64 Docker image builds, container startup, migrations, healthchecks,
  worker/beat execution and restart behavior on Oracle Ampere A1 (no VM).
- Public Caddy + DuckDNS + Let's Encrypt certificate issuance, HTTPS/HSTS
  headers, HTTP→HTTPS redirect, `/metrics` public denial (no host/DNS/cert).
- Real GitHub OAuth login, GitHub App installation/sync, signed webhook →
  worker → report, host PEM readability inside containers and JWT signing
  (no credentials/host).
- Real private Cloudflare R2 `PutObject`/`GetObject`/`DeleteObject`/purge/retry
  with pinned botocore checksum settings (no bucket/token).
- Staging backup/restore drill, rollback and secret rotation (no staging host).
- Historical Phase 19 local Compose smoke was not re-run; it predates these
  configuration changes.
- Frontend browser E2E (`npm run test:e2e`) was not run; no frontend files
  changed in this round.

## 8. Remaining risks

- **Compose startup requires the host secret source file**: `docker compose
  up`/container creation fails if `GITHUB_APP_PRIVATE_KEY_FILE` (default
  `/etc/cifi/github_app.pem`) does not exist even when GitHub App credentials
  are intentionally unused. If the GitHub App is enabled, operators must place
  the real GitHub-generated PEM outside the repo owned by `10001:10001` with
  mode `0400` on standard Linux rootful Docker (no userns-remap; rootless
  Docker/userns-remap requires the mapped host uid/gid and directory traversal);
  if intentionally disabled (`GITHUB_APP_ID` unset), a zero-byte empty
  non-secret placeholder file with the same ownership/mode outside the repo is
  safe because the application does not read/parse the PEM path when
  `GITHUB_APP_ID` is unset (including `migrate`), though it does not validate a
  real GitHub App integration. Missing, unreadable, empty/whitespace or invalid
  PEM content fails startup validation closed when `GITHUB_APP_ID` is set
  (final-review hardening). Compose ignores `uid`/`gid`/`mode` for file-backed
  secrets; host ownership/mode are authoritative. This is standard
  file-backed Compose secret behavior; a later Docker Desktop non-secret fixture
  probe confirmed read-only mounting and the Compose warning, but standard Linux
  host permission isolation was not validated there.
- **Unverified R2 compatibility**: R2's rejection/acceptance of botocore
  1.45.6 request behavior is based on documented R2 compatibility and pinned
  SDK defaults, not live testing. If R2 still rejects requests, an explicit
  `botocore.config.Config` code change (separately approved) may be required.
- **Unverified ARM64 runtime**: static manifests/locks show ARM64 availability,
  but no native build/runtime test has run. Capacity for Always Free Ampere A1
  (2 OCPU/12 GB) is subject to Oracle account eligibility/availability; no
  paid fallback is approved.
- **Forwarded scheme semantics**: nginx replaces `X-Forwarded-Proto` with
  `http` before FastAPI; current code does not use it for cookie/redirect/HSTS
  decisions, but future changes must account for this.
- **No automatic secret manager/rotation**: host env file + PEM file remain
  manual; secure escrow of `SECRET_KEY`, PEM and env file is required for
  disaster recovery.
- **Repository/admin and governance items**: owner reports (2026-12-27)
  Dependency graph, Dependabot alerts/security updates, secret
  scanning/push protection (where available) and `main` branch protection with
  the six required CI checks plus force-push/deletion blocking are enabled.
  Dependency graph is independently corroborated by public
  `/dependency-graph/sbom` `200` and dependency-graph update runs; branch
  protection/required checks and other security toggles remain owner-reported
  only (`401` unauthenticated API), and a post-enablement PR dependency-review
  run is pending. Remaining open items: Dependabot PR triage (13 PRs), license
  decision, observability baseline, backup RPO/RTO and deployment window
  approval.
- **Pre-existing uncommitted work**: the matrix and 11 Phase 23 docs remain
  uncommitted alongside these changes; all changes await owner review.

## 9. Prerequisites before deployment

- Owner review and explicit approval of this diff; then explicit approval to
  commit/push.
- Oracle Cloud Always Free Ampere A1 ARM64 VM (2 OCPU/12 GB target, eligible),
  SSH access, Docker Engine + Compose v2, outbound HTTPS to GitHub/R2/Let's
  Encrypt; security rules allowing only public 80/443 and SSH from owner IP.
- DuckDNS subdomain/token/DNS A/AAAA record and host-installed Caddy with
  automatic Let's Encrypt certificates, HSTS, HTTP→HTTPS redirect and
  `/metrics` denial.
- Private Cloudflare R2 bucket, scoped API token, account ID/endpoint, and
  lifecycle/backup decision.
- Staging GitHub OAuth App, GitHub App, webhook secret and callback/setup/
  webhook URLs configured for the real hostname. Host file at
  `GITHUB_APP_PRIVATE_KEY_FILE` (owned by `10001:10001`, mode `0400` on
  standard Linux rootful Docker; mapped host uid/gid under rootless/userns-remap;
  outside repo) must exist before `up`: real GitHub-generated PEM when the App
  is enabled, or a zero-byte empty non-secret placeholder with the same
  ownership/mode if the App is intentionally disabled.
- Host-only `.env.production` (mode `0600`, git-ignored) with all required
  values per `STAGING_SECRETS_CHECKLIST.md`; confirm the host file exists
  before `up`.
- Controlled synthetic GitHub test account/organization/repository; explicit
  synthetic-data-only policy acknowledged.
- Deployment window approval and evidence plan per
  `STAGING_INTEGRATION_TEST_PLAN.md` / `ARM64_STAGING_DEPLOYMENT.md`.

## 10. No commit / push / deployment statement

**No `git commit`, `git push`, deployment, provisioning, DNS/TLS/R2/GitHub
configuration, secret access, container build/start, or dependency upgrade was
performed.** All modifications remain in the working tree for owner review.

## 11. Final recommendation

The approved Phase 23 configuration and documentation changes are implemented
and statically validated; repository tests, type checks, lint (CI scope) and
diff hygiene pass. The staging environment is **not ready to deploy yet**
because infrastructure (Oracle ARM64 VM, DuckDNS/Caddy/TLS, R2 bucket/token,
GitHub OAuth/App/webhook/PEM, `.env.production`) does not exist and native
ARM64/runtime/R2/integration validation has not been executed. **Recommended
next step:** owner reviews this report and the full uncommitted diff, approves
(or requests changes to) the configuration, then provisions the prerequisites
and authorizes a bounded public staging deployment using synthetic data only.
