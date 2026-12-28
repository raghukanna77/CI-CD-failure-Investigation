# Phase 23 — Final Pre-Commit Second Review

**Date:** 2026-12-27
**Repository:** `/Users/kannansivakumar/ci-failure-investigator`
**Branch / HEAD:** `main` at `5ff53f78290a3804146831240084c9d2dcc3194c` (`5ff53f7`)
**Review scope:** final pre-commit second review of the uncommitted Phase 23
configuration/documentation changes, the optional GitHub App PEM Compose
behavior, and repository security-status reconciliation.
**State:** all changes remain **uncommitted**; **no commit, push, merge,
deployment, provisioning, GitHub setting change, DNS/Caddy/R2/OAuth
configuration, or secret access was performed**.

**Commit readiness verdict:** **READY FOR OWNER COMMIT APPROVAL** — no
outstanding correction identified within the reviewed working-tree diff, and
verification passes (section 6). This verdict applies **only** to committing
the reviewed changes after explicit owner approval; staging/production
deployment remains **NOT RELEASE READY** and is blocked by the unprovisioned
infrastructure, missing host/owner credentials and unexecuted live validation
listed in sections 7 and 9.

## 1. Previous implementation summary

Before this review, the working tree contained two layers of uncommitted work
relative to `main` HEAD `5ff53f7`:

1. **Pre-existing Phase 23 audit/documentation round:** modified
   `PRODUCTION_READINESS_MATRIX.md` and 11 untracked `docs/production/*.md`
   files (`BACKUP_AND_DISASTER_RECOVERY.md`,
   `CONTAINER_RELEASE_STRATEGY.md`, `DEPENDABOT_REVIEW.md`,
   `GITHUB_APP_SETUP.md`, `LICENSE_DECISION.md`, `OBSERVABILITY_READINESS.md`,
   `PHASE_23_STAGING_AND_INTEGRATION_REPORT.md`, `S3_STORAGE_SETUP.md`,
   `STAGING_DECISION.md`, `STAGING_INTEGRATION_TEST_PLAN.md`,
   `STAGING_SECRETS_CHECKLIST.md`). These were preserved.
2. **Owner-approved ARM64 staging configuration/documentation round:**
   - `docker-compose.prod.yml`: trusted proxy hops `1` → `2` for
     `Internet → Caddy → nginx → FastAPI`; file-backed Compose secret
     `github_app_private_key` from host
     `${GITHUB_APP_PRIVATE_KEY_FILE:-/etc/cifi/github_app.pem}` mounted
     read-only (`mode: 0444`) at `/run/secrets/github_app.pem` in `migrate`,
     `api`, `worker` and `beat`; `GITHUB_APP_PRIVATE_KEY_PATH` set to that
     container path; R2 pass-through environment defaults
     (`LOG_S3_SERVER_SIDE_ENCRYPTION:-true`,
     `AWS_REQUEST_CHECKSUM_CALCULATION:-when_supported`,
     `AWS_RESPONSE_CHECKSUM_VALIDATION:-when_supported`).
   - `.env.example`, deployment README/RUNBOOK, security architecture/threat
     model, matrix updates; static deployment/proxy-hop tests.
   - `docs/production/ARM64_STAGING_DEPLOYMENT.md` (15 sections) and
     `docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md`.
   - Prior validation recorded: Compose config with temporary placeholder env,
     targeted/full backend tests (362 passed, 206 skipped), Ruff/mypy,
     frontend typecheck/lint/tests, and `git diff --check`.

The prior round did not change application business logic, Dockerfiles,
workflows, migrations, lockfiles or Compose service/port/network topology. No
live staging, ARM64, R2, Caddy, GitHub or backup/restore validation was
executed.

## 2. Corrections made in this review

### 2.1 Optional-PEM fail-closed hardening (code + tests)

- `backend/app/core/config.py`: `github_private_key_pem` now treats an
  empty/whitespace-only PEM file as unconfigured (`None`) instead of returning
  `""`. With `GITHUB_APP_ID` set, an empty placeholder file now fails startup
  validation closed (`ValidationError`) instead of passing validation and
  failing later during JWT signing.
- `backend/app/api/deps.py`: `get_github_app_client` now raises
  `GitHubAppNotConfiguredError` immediately when `GITHUB_APP_ID` is unset,
  before reading `GITHUB_APP_PRIVATE_KEY_PATH` at all.
- `backend/tests/unit/test_config.py`: added tests for (a) `GITHUB_APP_ID` set
  with a whitespace-only PEM file is rejected, (b) an empty placeholder PEM
  file is safe/unconfigured when `GITHUB_APP_ID` is unset, and (c) production
  settings validation and `get_github_app_client` do not read the PEM path when
  the App is disabled.
- No authentication validation was weakened, no GitHub App config made
  mandatory, and no real or fake private key was created.

### 2.2 Optional-PEM documentation

Updated `docker-compose.prod.yml` comments, `.env.example`,
`docs/production/GITHUB_APP_SETUP.md`,
`docs/production/ARM64_STAGING_DEPLOYMENT.md`,
`docs/production/STAGING_SECRETS_CHECKLIST.md`,
`docs/production/STAGING_DECISION.md`,
`docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md`, and
`docs/deployment/README.md` / `docs/deployment/RUNBOOK.md` to record:

- GitHub App credentials are genuinely optional; the PEM path is not read when
  `GITHUB_APP_ID` is unset (including the `migrate` job, which imports
  `get_settings()` via `alembic/env.py`).
- Compose file-backed secrets require the host source file to exist at
  container creation/`up`; `docker compose config` validates without it.
- When the App is intentionally disabled, a zero-byte empty non-secret host
  placeholder file at `GITHUB_APP_PRIVATE_KEY_FILE` (mode `0400`, owned by
  `10001:10001` on standard Linux rootful Docker; mapped host uid/gid for
  rootless/userns-remap; outside the repo) is safe and contains no key material.
- When the App is enabled, the real GitHub-generated PEM is required;
  empty/whitespace files fail closed.
- Environment-sourced Compose secrets, bind mounts and split override files
  were evaluated but not adopted: they would move the PEM into the environment
  or change the approved single-file/host-only secret contract.

### 2.3 Repository security status reconciliation

Reconciled current-state docs to the owner-reported 2026-12-27 repository
settings while preserving dated historical snapshots
(`PHASE_23_INITIAL_AUDIT.md`, prior audit sections of
`PHASE_23_STAGING_AND_INTEGRATION_REPORT.md`, `CHANGELOG.md`,
`DEVELOPMENT_PROGRESS.md`):

- Updated `PRODUCTION_READINESS_MATRIX.md` (three rows moved from
  `CONFIGURATION REQUIRED` to `IMPLEMENTED — LIVE VERIFICATION PENDING` based on
  owner-reported settings; summary counts now 35/10/11/2/1/5/0 over 64 rows),
  `docs/production/STAGING_DECISION.md`,
  `docs/production/DEPENDABOT_REVIEW.md`,
  `docs/production/STAGING_INTEGRATION_TEST_PLAN.md`,
  `docs/production/ARM64_STAGING_DEPLOYMENT.md`,
  `docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md`,
  `docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md`,
  `docs/ci-cd/README.md`, `docs/security/SECURITY_ARCHITECTURE.md`,
  `docs/security/THREAT_MODEL.md`, `docs/architecture/overview.md` and
  `docs/deployment/RUNBOOK.md`.
- Updated the static docs assertion in
  `backend/tests/unit/test_ci_config.py` to match the new branch-protection
  wording in `docs/ci-cd/README.md`.
- Explicitly labelled owner-reported settings as owner-reported (not
  independently verified) except where public evidence was observed.

No GitHub settings, infrastructure, secrets, DNS, Caddy, R2 or OAuth/App
configuration were changed.

### 2.4 Focused PEM permission correction (Compose `mode`/`uid`/`gid` removed)

**Root cause:** `docker-compose.prod.yml` declared `mode: 0444` on the file-backed
Compose secret mounts for `migrate`, `api`, `worker` and `beat`. Compose ignores
`uid`, `gid` and `mode` for file-backed secrets (they are bind mounts), so the
attribute was misleading: it emitted `secrets 'uid', 'gid' and 'mode' are not
supported, they will be ignored` and suggested host file permissions could be
controlled from Compose when they cannot. The backend services run as verified
uid/gid `10001:10001` (see `backend/Dockerfile`: `groupadd --gid 10001 cifi`,
`useradd --uid 10001 --gid 10001`, `USER 10001:10001`; no Compose `user:`
override on the four services), so host ownership/mode — not Compose attributes —
are authoritative for the mounted PEM.

**Correction applied:**
- Removed `mode: 0444` from all four file-backed PEM secret mounts in
  `docker-compose.prod.yml` (the mount stays read-only at
  `/run/secrets/github_app.pem`; Compose file-backed secrets are read-only bind
  mounts regardless of host write bits).
- Added host-ownership comments to `docker-compose.prod.yml` documenting that on
  standard Linux rootful Docker without userns-remap the host file must be owned
  by `10001:10001` with mode `0400` in a `root:root` `0700` directory, and that
  rootless Docker/userns-remap requires the mapped host uid/gid. See
  `docs/production/ARM64_STAGING_DEPLOYMENT.md` section 7.
- Updated `.env.example`, `docs/production/GITHUB_APP_SETUP.md`,
  `docs/production/ARM64_STAGING_DEPLOYMENT.md`,
  `docs/production/STAGING_SECRETS_CHECKLIST.md`, `docs/production/STAGING_DECISION.md`,
  `docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md`, and
  `docs/deployment/README.md` / `docs/deployment/RUNBOOK.md` to replace all
  stale `mode 0444` / `0400`/`0600` "owned by the deployment operator" claims
  with the exact contract: host directory `/etc/cifi` (`root:root`, `0700`);
  host PEM owned `10001:10001`, mode `0400` (rootless/userns-remap: mapped host
  uid/gid, mode `0400`); zero-byte placeholder uses the same ownership/mode when
  the App is disabled and does not validate a real App integration; never print
  or world-read a real key; verify metadata only via `stat`/`namei`/container
  `stat`/`os.access`.
- Hardened `backend/app/core/config.py`: missing/unreadable/non-UTF-8 PEM file
  raises a clear `ValidationError` when `GITHUB_APP_ID` is set; invalid
  (non-PEM/non-RSA) content is rejected with `load_pem_private_key` without
  echoing key content; empty/whitespace placeholder stays `None`/unconfigured
  when the App is disabled.
- Added unit tests in `backend/tests/unit/test_config.py` for valid-key-file
  acceptance, invalid-content rejection (canary not echoed), unreadable-file
  rejection, and disabled-App non-parsing; updated
  `backend/tests/unit/test_deployment_config.py` to assert exact four-service
  mounts with no `mode:`/`uid:`/`gid:`/`0444` anywhere in Compose, consistent
  container path, read-only semantics, all four services share the verified
  non-root runtime identity, and docs/`.env.example` document `10001:10001`,
  `0400`, rootless/userns-remap, the mode limitation and the placeholder rules
  without claiming Compose `mode` controls host permissions.

## 3. Optional PEM behavior and final recommendation

### 3.1 Verified behavior (code inspection + unit tests)

| Question | Finding |
|---|---|
| Are GitHub App credentials genuinely optional? | **Yes.** `github_app_id` is `int \| None = None`; validation requires a private key only when `GITHUB_APP_ID` is set; production requires `GITHUB_WEBHOOK_SECRET` only when the App is configured. Unset App leaves installation endpoints returning `503 github_app_not_configured`. |
| Does the App read the PEM when `GITHUB_APP_ID` is absent? | **No.** `github_app_configured` short-circuits on `github_app_id is None`; `get_github_app_client` now raises before reading `github_private_key_pem`; settings validation only checks the key inside `if self.github_app_id is not None`. |
| Is an empty non-secret placeholder file safe when disabled? | **Yes, when `GITHUB_APP_ID` is unset and the file is a zero-byte placeholder outside the repo.** Compose requires a source file at `up`; the app never reads it while disabled. It contains no key material. |
| Does `migrate` behave the same? | **Yes for settings validation.** `alembic/env.py` imports `get_settings()`; the same validator runs and does not read the PEM path when `GITHUB_APP_ID` is unset. The migration container mounts the same Compose secret and receives `GITHUB_APP_PRIVATE_KEY_PATH`. |
| Is enabling the App fail-closed if the PEM is empty? | **Yes after this review's correction.** Empty/whitespace-only PEM files resolve to `None`; `GITHUB_APP_ID` set + empty/unreadable/missing PEM raises `ValidationError` at settings validation, and production requires `GITHUB_WEBHOOK_SECRET`. |
| Does Compose `config` require the host PEM file? | **No.** `docker compose ... config` exited `0` with a nonexistent default host path and with an empty placeholder path. Compose container creation/`up` does require the file; runtime behavior was not executed (Docker daemon unavailable). |
| Is there a cleaner optional-secret arrangement? | **No clearly cleaner option adopted.** Compose file-backed secrets have no optional-file switch today. Environment-sourced secrets (`environment:`/`env_file`) were evaluated: Compose config renders with the variable unset/empty, but this would move the PEM into environment/env files, complicate newline handling and change the approved host-only secret design. Bind mounts/split override files would change the single-file Compose architecture. The existing file-backed secret remains, with documented owner action. |

### 3.2 Final recommendation

- **If the GitHub App is disabled for staging (`GITHUB_APP_ID` unset):**
  create a zero-byte empty host placeholder file at
  `/etc/cifi/github_app.pem` (or the configured
  `GITHUB_APP_PRIVATE_KEY_FILE`) with mode `0400`, owned by `10001:10001` on
  standard Linux rootful Docker (mapped host uid/gid for rootless/userns-remap),
  outside the repository. Do not create a key-shaped placeholder or any key
  material in the repository.
- **If the GitHub App is enabled:** place the real GitHub-generated PEM at that
  host-only path (mode `0400`, owned by `10001:10001` on standard Linux rootful
  Docker; mapped host uid/gid for rootless/userns-remap) and configure
  `GITHUB_APP_ID`, `GITHUB_APP_SLUG` and `GITHUB_WEBHOOK_SECRET`; never commit
  or paste the PEM. Startup validation fails closed if the PEM is missing,
  unreadable, empty/whitespace or invalid.
- **Runtime caveat:** a bounded Docker Desktop runtime probe with a temporary
  non-secret fixture was executed locally (section 6): container ran as
  `uid=10001(cifi) gid=10001(cifi)`, secret at `/run/secrets/github_app.pem`
  showed `10001:10001 400` and `readable=True`, write failed (read-only/EROFS),
  host fixture unchanged. Full `docker compose up`/stack startup with the real
  PEM was not run (no staging host/credentials), and Docker Desktop file sharing
  does not prove standard Linux host uid/gid isolation — that must be validated
  on the target Oracle ARM64 Linux host during staging entry.

## 4. Repository security status reconciliation

Owner-reported 2026-12-27 status vs evidence gathered read-only in this review:

| Setting | Owner report | Independently observed / verified | Genuinely remaining |
|---|---|---|---|
| Dependency graph | Enabled | **Corroborated:** public `GET /dependency-graph/sbom` returned `200` SPDX JSON (216,599 bytes; previously `404`); dependency-graph update runs `52064264748` and `52065050045` completed `success` on `main` | Post-enablement PR CI run to confirm dependency-review passes |
| Dependabot alerts and security updates | Enabled | **Not independently verified:** unauthenticated `security_and_analysis` is `null`; public Dependabot alerts page returns `404` without auth/admin visibility | Verify toggles/alerts in repository settings with admin access |
| Secret scanning and push protection | Enabled where available | **Not independently verified:** requires repository-admin visibility (`security_and_analysis` null/API not readable) | Verify settings with admin access; test secret-push blocking |
| `main` branch protection | Configured; six required checks (`Workflow lint`, `Backend checks`, `Frontend checks`, `Security scans`, `Container build and scan`, `Playwright E2E`); force pushes/deletion blocked | **Not independently verified:** unauthenticated branch-protection API returns `401 Requires authentication`; no admin token/UI used | Independent read-only confirmation from owner/admin UI/API or redacted evidence; verify direct push rejection/PR requirement |
| Dependency-review PR gate | Unblocked by Dependency graph enablement | **Pending:** last observed PR CI run `51989367794` (2026-12-26, before enablement) failed dependency review; no post-enablement PR run observed | Rerun CI on a benign/Dependabot PR and confirm dependency review succeeds; verify high/critical changes fail |
| Dependabot PR triage | Owner decision | 13 open PRs remain; none merged or auto-merged | Owner triage/merge decisions under normal CI and compatibility review |
| CodeQL alert visibility | — | Workflow/remote runs previously verified; alert visibility requires admin access if not public | Optional admin review |

Matrix reconciliation: three rows moved from `CONFIGURATION REQUIRED` to
`IMPLEMENTED — LIVE VERIFICATION PENDING` (branch protection, repository
security settings, dependency-review PR gate). Current counts over 64 rows:
**35 VERIFIED COMPLETE, 10 IMPLEMENTED — LIVE VERIFICATION PENDING, 11
ENGINEERING REQUIRED, 2 CONFIGURATION REQUIRED, 1 INFRASTRUCTURE REQUIRED,
5 OWNER DECISION REQUIRED, 0 BLOCKED**. Historical statements in the earlier
audit report are explicitly marked as the 2026-12-26 snapshot; current-state
docs no longer say Dependency graph is disabled or branch protection is
Planned. The matrix's final recommendation remains **NOT RELEASE READY — not
ready for staging today**.

## 5. Full changed-file list

### 5.1 Tracked modified files (15)

| File | Review-round / prior-round change |
|---|---|
| `.env.example` | Proxy hops `2`, host PEM path contract/empty-placeholder note, R2 profile variables and defaults |
| `PRODUCTION_READINESS_MATRIX.md` | Implementation evidence updates, owner-reported security reconciliation, three status changes, counts 35/10/11/2/1/5/0, final review link |
| `backend/app/api/deps.py` | `get_github_app_client` checks `github_app_id is None` before reading PEM |
| `backend/app/core/config.py` | Empty/whitespace PEM file resolves to `None` (fail closed when App ID set) |
| `backend/tests/unit/test_config.py` | Three new optional-PEM/fail-closed/client-not-configured tests |
| `backend/tests/unit/test_ci_config.py` | Static assertion updated for reconciled branch-protection wording in `docs/ci-cd/README.md` |
| `backend/tests/unit/test_deployment_config.py` | Proxy hops `2`, PEM secret mounts on exactly four services, R2 pass-through/defaults, ARM64 doc sections |
| `backend/tests/unit/test_rate_limit.py` | Two-hop Caddy + nginx client-IP resolution with spoofed left-most header |
| `docker-compose.prod.yml` | Proxy hops `2`, R2 pass-through env, file-backed PEM secret mounted read-only in `migrate`/`api`/`worker`/`beat`, optional-placeholder comment |
| `docs/architecture/overview.md` | Branch protection/repository-security owner-reported reconciliation |
| `docs/ci-cd/README.md` | Repository settings/branch-protection/dependency-review status reconciliation |
| `docs/deployment/README.md` | Caddy/proxy hops `2`, host PEM secret/optional placeholder, R2 profile, historical caveats |
| `docs/deployment/RUNBOOK.md` | Host PEM/Caddy/R2/rotation/rollback guidance; branch-protection status comment; optional placeholder safety |
| `docs/security/SECURITY_ARCHITECTURE.md` | Proxy hops `2`; dependency-review/owner-reported repository-settings reconciliation |
| `docs/security/THREAT_MODEL.md` | Proxy hops `2`; planned/implemented supply-chain status reconciliation |

### 5.2 Untracked files in `docs/production/` (14, including this report)

Pre-existing Phase 23 documentation files preserved and, where applicable,
updated for the finalized owner decisions/configuration and security status:

- `BACKUP_AND_DISASTER_RECOVERY.md`
- `CONTAINER_RELEASE_STRATEGY.md`
- `DEPENDABOT_REVIEW.md`
- `GITHUB_APP_SETUP.md`
- `LICENSE_DECISION.md`
- `OBSERVABILITY_READINESS.md`
- `PHASE_23_STAGING_AND_INTEGRATION_REPORT.md`
- `S3_STORAGE_SETUP.md`
- `STAGING_DECISION.md`
- `STAGING_INTEGRATION_TEST_PLAN.md`
- `STAGING_SECRETS_CHECKLIST.md`

New files from the configuration/documentation and final-review rounds:

- `ARM64_STAGING_DEPLOYMENT.md`
- `PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md`
- `PHASE_23_FINAL_PRECOMMIT_REVIEW.md` (this report)

Historical records intentionally left unchanged and dated:
`docs/production/PHASE_23_INITIAL_AUDIT.md`, `CHANGELOG.md`,
`DEVELOPMENT_PROGRESS.md`.

No other files are modified or untracked; full inventory and tracked diff are
in appendices A–C.

## 6. Test commands and actual results

Environment: macOS arm64 host; Docker Compose v2.39.2-desktop.1; backend
`uv` virtualenv with frozen lockfile. All Compose checks used temporary
placeholder env files under the approved temp directory (containing only
non-secret placeholder strings), never the repository `.env`; temp files were
removed after use.

| Check | Command | Actual result |
|---|---|---|
| Production Compose config (default AWS S3/MinIO profile) | `APP_ENV_FILE=<tmp-default> docker compose --env-file <tmp-default> -f docker-compose.prod.yml config --format json` | **Passed**, exit `0`; defaults rendered `LOG_S3_SERVER_SIDE_ENCRYPTION=true`, `AWS_REQUEST_CHECKSUM_CALCULATION=when_supported`, `AWS_RESPONSE_CHECKSUM_VALIDATION=when_supported` |
| Production Compose config (R2 profile) | Same with temp R2 placeholder overrides (`LOG_STORAGE_BACKEND=s3`, bucket/endpoint placeholders, `LOG_S3_SERVER_SIDE_ENCRYPTION=false`, checksum values `when_required`) | **Passed**, exit `0`; rendered `false` / `when_required` / `when_required` and placeholder bucket/endpoint |
| PEM secret mount behavior (missing host PEM during `config`) | Same with host `GITHUB_APP_PRIVATE_KEY_FILE` pointing to a nonexistent temp path | **Passed** `config` exit `0`; no host file required for config interpolation |
| PEM secret mount behavior (empty placeholder host file during `config`) | Same with a zero-byte temp PEM file and `GITHUB_APP_PRIVATE_KEY_FILE` set to it | **Passed** `config` exit `0`; top-level secret file resolved to that path |
| Docker Desktop runtime probe (temp non-secret fixture) | `docker compose run --rm --no-deps api` with `GITHUB_APP_PRIVATE_KEY_FILE` set to a temp `0400` fixture; inspect secret mount, write attempt, host fixture before/after | **Passed on Docker Desktop (macOS), not a standard-Linux proof:** container ran as `uid=10001(cifi) gid=10001(cifi)`; secret at `/run/secrets/github_app.pem` showed `10001:10001 400`, `readable=True`; write attempt failed with read-only/EROFS; host fixture stayed `400` unchanged before and after; Docker Desktop file-sharing translates ownership/mode so host-permission isolation could not be validated (must be validated on target Oracle ARM64 Linux). Temp fixture/container/network removed. |

| Rendered service/mount/proxy checks | Parse JSON output of `docker compose ... config --format json` | **Verified:** `api`, `worker`, `beat` have `RATE_LIMIT_TRUSTED_PROXY_HOPS=2`; `migrate` has PEM path and secret; secret `github_app_private_key` mounted at `/run/secrets/github_app.pem` with no `uid`/`gid`/`mode` attributes on exactly `migrate`, `api`, `worker`, `beat`; `postgres`, `redis`, `db-init`, `frontend` have no secrets; only frontend publishes a port, bound `127.0.0.1:8080`; `postgres`/`redis`/`api`/`worker`/`beat`/`migrate` publish no ports |
| Proxy client-IP resolution | `uv run --frozen pytest tests/unit/test_rate_limit.py -q` (and full suite) | **Passed** — includes `test_caddy_plus_nginx_chain_resolves_real_client_ip`: `6.6.6.6, 203.0.113.44, 127.0.0.1` with hops `2` resolves `203.0.113.44`; spoofed left-most ignored (one hop would resolve `127.0.0.1`) |
| Targeted config/deployment/CI/docs tests | `uv run --frozen pytest tests/unit/test_config.py tests/unit/test_ci_config.py tests/unit/test_deployment_config.py tests/unit/test_rate_limit.py tests/unit/test_repo_docs_quality.py` | **Passed** — `91 passed`, 1 warning in 0.30s |
| Full backend suite | `uv run --frozen pytest` | **Passed** — `371 passed, 206 skipped, 1 warning in 9.03s` (206 skips are existing conditional/integration tests; increase reflects new PEM permission/deployment tests) |
| Ruff check | `uv run --frozen ruff check app tests scripts` | **Passed** — `All checks passed!` |
| Ruff format check | `uv run --frozen ruff format --check app tests scripts` | **Passed** — `145 files already formatted` |
| Mypy | `uv run --frozen mypy app` | **Passed** — `Success: no issues found in 94 source files` |
| `git diff --check` | `git diff --check` | **Passed** — no output, exit `0` |
| Secret-pattern scan | Grep across changed/added files and `docs/production/*.md` for private-key headers | Only the pre-existing fake PEM test fixture in `backend/tests/unit/test_config.py` (unchanged by this diff) and the existing redaction regex match; no new private-key material in changed/added files |

Notes:

- Before this report existed, docs quality and full-suite runs failed only on
  two broken relative links to this not-yet-created report; creating this file
  resolved them, and the suite was re-run afterward (results below).
- Frontend typecheck/lint/tests were not re-run in this review because no
  frontend files changed; the prior round recorded typecheck/lint clean and 12
  Vitest tests passing across 3 files.
- `docker compose up`/full stack startup was not run (no staging host/credentials); however a bounded Docker Desktop runtime probe with a temporary non-secret fixture WAS executed locally (see table row above). It confirmed the read-only secret mount and verified container UID/GID `10001:10001`, but Docker Desktop file sharing does not prove standard Linux host uid/gid isolation — that must be validated on the target Oracle ARM64 Linux host.

### Final re-run after creating this report

After this report file existed, the verification commands were re-run and
passed:

- `uv run --frozen pytest` → **371 passed, 206 skipped, 1 warning in 9.03s**
  (1 Starlette/httpx deprecation warning; skips are existing
  conditional/integration tests).
- `uv run --frozen pytest tests/unit/test_config.py tests/unit/test_ci_config.py tests/unit/test_deployment_config.py tests/unit/test_rate_limit.py tests/unit/test_repo_docs_quality.py`
  → **91 passed, 1 warning in 0.30s**.
- `uv run --frozen pytest tests/unit/test_rate_limit.py` → **13 passed, 1
  warning in 0.01s**.
- `uv run --frozen pytest tests/unit/test_repo_docs_quality.py` → **3 passed, 1
  warning in 0.01s**.
- `uv run --frozen ruff check app tests scripts` → `All checks passed!`.
- `uv run --frozen ruff format --check app tests scripts` → `145 files already
  formatted`.
- `uv run --frozen mypy app` → `Success: no issues found in 94 source files`.
- `git diff --check` → no output, exit `0`.
- New optional-PEM tests (`test_github_app_id_rejects_empty_private_key_file`,
  `test_empty_placeholder_pem_is_safe_when_github_app_disabled`,
  `test_disabled_github_app_does_not_read_or_require_pem_file`) passed within
  the runs above.

## 7. Remaining unverified behavior

None of the following was executed or claimed as validated in this review:

- Full `docker compose up` stack startup / `migrate` startup with the secret
  and the missing-file failure path were not run (no staging host/credentials);
  a bounded Docker Desktop `docker compose run` probe with a temporary
  non-secret fixture DID confirm container creation with the secret, runtime
  secret file ownership/mode inside the container (`10001:10001 400`,
  read-only) and host fixture unchanged — but Docker Desktop file sharing does
  not prove standard Linux host uid/gid isolation, so that remains to be
  validated on the target Oracle ARM64 Linux host. The environment-sourced
  secret alternative was evaluated at config level only.
- Native ARM64 builds/runtime on Oracle Cloud Always Free Ampere A1 (2 OCPU /
  12 GB target), migrations, healthchecks, worker/beat execution, restart and
  rollback.
- Public DuckDNS DNS, host Caddy, Let's Encrypt certificate issuance,
  HTTPS/HSTS/redirect behavior, public `/metrics` denial and ingress
  restrictions.
- Real Cloudflare R2 PutObject/GetObject/DeleteObject/purge/retry and pinned
  botocore checksum behavior; only config interpolation was verified.
- Real GitHub OAuth login/callback/logout, GitHub App installation/sync, host
  PEM readability/JWT signing, signed webhook delivery → worker → report, and
  GitHub log retrieval.
- Deployed authenticated Playwright E2E, backup/restore drill, rollback and
  secret rotation on a staging host.
- Post-enablement pull-request CI run confirming dependency review passes;
  independent verification of owner-reported branch protection/required checks,
  force-push/deletion blocking, secret scanning/push protection and Dependabot
  alerts/security-update toggles (public APIs returned `401`/did not expose
  them).
- The pre-existing Phase 19 local Compose smoke and historical validation were
  not re-executed for this configuration.

## 8. Security review findings

- **No new secret exposure:** no real/fake private key created; no `.env`,
  `.env.production` or PEM contents read/printed. Changed/added files contain
  only placeholders and documentation of non-secret empty placeholder files.
  The only private-key-shaped text matched is the pre-existing fake test fixture
  in `backend/tests/unit/test_config.py` (unchanged) and the existing redaction
  pattern.
- **Compose rendering and hardening preserved:** YAML/anchors render through
  `docker compose config`; `read_only`, `cap_drop: ALL`,
  `no-new-privileges:true`, internal datastore networks and frontend loopback
  binding are unchanged; secrets are mounted only on the four backend/migration
  services (no `uid`/`gid`/`mode` attributes; host ownership `10001:10001`
  mode `0400` authoritative on standard Linux rootful Docker); no new
  published ports.
- **Environment precedence is intentional:** Compose `environment:` overrides
  `env_file`; R2 values pass through from the host env with AWS SDK/S3 defaults
  preserved; `GITHUB_APP_PRIVATE_KEY_PATH` is set for `api`/`worker`/`beat`
  via `x-backend-env` and explicitly for `migrate`; proxy hops `2` matches the
  documented Caddy + nginx chain and is covered by the spoofed-IP test.
- **Optional-PEM correction is fail-closed:** empty/whitespace PEM files no
  longer satisfy validation when `GITHUB_APP_ID` is set; disabled App paths
  short-circuit before reading the PEM; migration uses the same settings
  validation; inline `GITHUB_APP_PRIVATE_KEY` behavior and production webhook
  validation are unchanged.
- **Residual security risks/notes:** Compose requires the host file to exist at
  `up`; empty placeholder safety depends on keeping `GITHUB_APP_ID` unset (an
  operator mistake of setting App ID with an empty placeholder now fails
  validation closed); no secret manager/rotation automation; no datastore
  TLS/ACL, audit retention, per-tenant quota, registry signing/CD; owner-reported
  repository protection settings are not independently verified and no
  post-enablement dependency-review PR run has been observed; all live staging
  security tests (TLS/HSTS, headers, `/metrics` denial, webhook signature,
  redaction on real logs, R2 private-bucket policy) remain unexecuted.
- **Documentation honesty:** current-state docs distinguish owner-reported
  settings from independent evidence; historical audit/report statements are
  marked dated; no completion claim exceeds observed evidence; links/fences are
  validated by the docs quality suite.

## 9. Deployment blockers

- Owner review and explicit commit/push approval of the uncommitted changes
  (this review does not authorize commit or push).
- Owner-controlled `.env.production` (mode `0600`, git-ignored) with real
  staging values and host file at `GITHUB_APP_PRIVATE_KEY_FILE` (real
  GitHub-generated PEM if App enabled, or a zero-byte empty non-secret
  placeholder outside the repo if App intentionally disabled) are absent.
- Oracle Cloud Always Free Ampere A1 ARM64 VM (2 OCPU / 12 GB target, subject
  to eligibility/capacity), SSH access, Docker Engine + Compose v2 and firewall
  rules (80/443 public; SSH owner IP only) are not provisioned.
- DuckDNS hostname/token/records, host-installed Caddy, Let's Encrypt
  certificate, HTTP→HTTPS redirect, HSTS and public `/metrics` denial are not
  configured or verified.
- Private Cloudflare R2 bucket, scoped API token, account ID/endpoint and live
  storage/checksum validation are absent.
- Staging GitHub OAuth App, GitHub App, webhook secret, host PEM and
  callback/setup/webhook URLs are not configured; live auth/sync/webhook
  validation is unexecuted.
- Docker Desktop daemon is available locally (28.3.3, linux/aarch64); a bounded
  runtime probe with a temporary non-secret fixture confirmed the read-only PEM
  secret mount, container uid/gid `10001:10001`, and host fixture unchanged,
  but Docker Desktop file sharing does not prove standard Linux host uid/gid
  isolation — native ARM64 build/runtime/drills and host permission isolation
  remain unverified on the target Oracle ARM64 Linux host.
- Independent verification of owner-reported branch protection/security toggles
  and a post-enablement PR dependency-review run remain pending (owner-reported
  settings are recorded, not independently confirmed).
- Dependabot PR triage (13 open PRs), license selection, observability baseline,
  backup RPO/RTO/offsite automation, secret-manager selection, registry
  publishing/signing/CD, parent-home `.gitignore` decision and deployment
  window approval remain open owner/engineering items.
- No staging/production deployment is authorized until the above are resolved
  and live validation per `STAGING_INTEGRATION_TEST_PLAN.md` is executed.

## 10. Commit readiness recommendation

**Verdict: READY FOR OWNER COMMIT APPROVAL.**

Rationale: the optional-PEM behavior is now safely implemented and tested
(empty/whitespace/missing/unreadable/invalid PEM fails closed when the App is
enabled; disabled App never reads the PEM, including `migrate`); the focused
PEM permission correction removed the ignored Compose `mode: 0444` attributes
from file-backed secrets, documented host ownership `10001:10001` mode `0400`
(verified container uid/gid) as authoritative on standard Linux rootful Docker
with rootless/userns-remap caveats; the Compose configuration, R2/AWS defaults,
PEM mount placement, proxy-hop resolution, backend tests, Ruff/mypy, docs
quality and diff hygiene pass; repository security status is reconciled with
explicit owner-reported vs independent-evidence distinctions; no secrets or
unintended pre-existing changes were introduced. All required corrections
within the reviewed working tree are complete.

This recommendation is **limited to committing the reviewed changes** after
explicit owner approval. **No commit, push, merge, deployment, provisioning,
GitHub setting change, DNS/Caddy/R2/OAuth configuration, or secret access has
been performed by this review.** Staging/production deployment is **not ready**
(see sections 7 and 9) and remains separately gated on owner provisioning and
authorization.

---

## Appendix A. Full tracked-file diff (`git diff`)

Output of `git diff` at review time (15 tracked files; 1599 lines).
On N lines, the `](` link delimiter inside quoted Markdown links is
shown as `](` (backslash between `]` and `(`) so the repository
Markdown link checker does not parse embedded diff text as links;
run `git diff` for the byte-exact raw output.

diff --git a/.env.example b/.env.example
index bbe4152..6696c2a 100644
--- a/.env.example
+++ b/.env.example
@@ -18,10 +18,16 @@ APP_DB_PASSWORD=replace-with-a-runtime-db-password
 #   GITHUB_OAUTH_REDIRECT_URI=https://app.example.com/api/v1/auth/github/callback
 #   CORS_ALLOW_ORIGINS=[]                      (same-origin deployment)
 #   RATE_LIMIT_ENABLED=true
-#   RATE_LIMIT_TRUSTED_PROXY_HOPS=1            (bundled nginx appends client IP)
+#   RATE_LIMIT_TRUSTED_PROXY_HOPS=2            (Caddy + bundled nginx append client IP)
+#   GITHUB_APP_PRIVATE_KEY_FILE=/etc/cifi/github_app.pem  (host-only PEM path; outside repo; owned by 10001:10001 mode 0400 on standard Linux rootful Docker)
+#   GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem  (container path; Compose sets this)
+#   LOG_STORAGE_BACKEND=s3                     (owner-approved staging profile: Cloudflare R2)
+#   LOG_S3_SERVER_SIDE_ENCRYPTION=false        (R2 profile; see S3 section below)
+#   AWS_REQUEST_CHECKSUM_CALCULATION=when_required
+#   AWS_RESPONSE_CHECKSUM_VALIDATION=when_required
 #   METRICS_ENABLED=false                      (set true + METRICS_BEARER_TOKEN to enable)
 #   DOCS_ENABLED=false                         (default in production)
-#   FRONTEND_PORT=8080                         (loopback host port for the TLS proxy)
+#   FRONTEND_PORT=8080                         (loopback host port for Caddy)
 # Use APP_ENV_FILE=/path/to/file to override the default .env.production path.
 # Compose injects container DATABASE_URL (cifi_app) and REDIS_URL
 # (redis://:<REDIS_PASSWORD>@redis:6379/0); POSTGRES_PASSWORD is used only by
@@ -76,6 +82,8 @@ RATE_LIMIT_READ_REQUESTS=600
 RATE_LIMIT_WEBHOOK_REQUESTS=120
 # Number of reverse proxies you control that append X-Forwarded-For. Keep 0
 # unless the API is behind a known proxy chain (otherwise headers are ignored).
+# Production Compose sets 2 for the approved Internet -> Caddy -> nginx ->
+# FastAPI chain; do not trust client-supplied headers.
 RATE_LIMIT_TRUSTED_PROXY_HOPS=0
 RATE_LIMIT_KEY_PREFIX=cifi:ratelimit

@@ -115,6 +123,23 @@ SECRET_KEY=
 GITHUB_APP_ID=
 GITHUB_APP_SLUG=
 GITHUB_APP_PRIVATE_KEY=
+# Production Compose mounts the host PEM (GITHUB_APP_PRIVATE_KEY_FILE, default
+# /etc/cifi/github_app.pem) read-only at /run/secrets/github_app.pem and sets
+# GITHUB_APP_PRIVATE_KEY_PATH to that container path for migrate/api/worker/beat.
+# Keep the PEM outside the repository and image. File-backed Compose secrets are
+# bind mounts: Compose ignores `uid`, `gid` and `mode` attributes on them, so
+# host ownership/mode are authoritative. The backend runs as uid/gid 10001:10001;
+# on standard Linux rootful Docker (no userns-remap), create /etc/cifi (root:root
+# 0700) and install the file owned by 10001:10001 with mode 0400. Rootless Docker
+# or userns-remap requires the mapped host uid/gid (see docs/production/
+# ARM64_STAGING_DEPLOYMENT.md section 7). Never make a real key world-readable.
+# Compose requires the host file at `up`; if GitHub App is intentionally
+# disabled (GITHUB_APP_ID unset), a zero-byte empty placeholder file owned by
+# 10001:10001 with mode 0400 is safe (the app does not read/parse the PEM when
+# GITHUB_APP_ID is unset, and it does not validate a real App integration).
+# When enabled, provide the real PEM; missing, unreadable, empty/whitespace or
+# invalid PEM content fails startup validation.
+# GITHUB_APP_PRIVATE_KEY_FILE=/etc/cifi/github_app.pem
 # GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem
 GITHUB_API_BASE_URL=https://api.github.com
 GITHUB_MAX_RETRIES=3
@@ -150,7 +175,27 @@ LOG_SYNC_MAX_RUNS=20
 # LOG_S3_ACCESS_KEY_ID=
 # LOG_S3_SECRET_ACCESS_KEY=
 # LOG_S3_USE_SSL=true
+# Default true sends SSE-S3 (AES256) for AWS S3/MinIO. Leave this default
+# unchanged for ordinary S3/MinIO deployments.
 # LOG_S3_SERVER_SIDE_ENCRYPTION=true
+#
+# Cloudflare R2 staging profile (private bucket; no public access):
+# R2 encrypts objects at rest automatically with AES-256 but does not implement
+# the SSE-S3 x-amz-server-side-encryption request header on PutObject, so set
+# LOG_S3_SERVER_SIDE_ENCRYPTION=false for R2. R2 also does not support
+# full-object CRC-32 checksums, so tell botocore to compute/validate checksums
+# only when required. Replace placeholders locally; never commit credentials.
+# LOG_STORAGE_BACKEND=s3
+# LOG_S3_BUCKET=<staging-logs-bucket>
+# LOG_S3_PREFIX=logs
+# LOG_S3_REGION=auto
+# LOG_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com
+# LOG_S3_ACCESS_KEY_ID=<r2-access-key-id>
+# LOG_S3_SECRET_ACCESS_KEY=<r2-secret-access-key>
+# LOG_S3_USE_SSL=true
+# LOG_S3_SERVER_SIDE_ENCRYPTION=false
+# AWS_REQUEST_CHECKSUM_CALCULATION=when_required
+# AWS_RESPONSE_CHECKSUM_VALIDATION=when_required

 # --- Background orchestration (Phase 11: Celery + Redis) ---
 # Redis is the task broker only; PostgreSQL is the source of truth for job
diff --git a/PRODUCTION_READINESS_MATRIX.md b/PRODUCTION_READINESS_MATRIX.md
index 0937c24..2ac00c3 100644
--- a/PRODUCTION_READINESS_MATRIX.md
+++ b/PRODUCTION_READINESS_MATRIX.md
@@ -1,16 +1,35 @@
 # Production Readiness Matrix

-> **Phase 23 — Milestone 23.1 (initial read-only audit) plus post-audit
-> credential-independent hardening.**
+> **Phase 23 — Milestone 23.1 (initial read-only audit), post-audit
+> credential-independent hardening, and 2026-12-27 production-readiness
+> documentation update.**
 > Initial audit: 2026-12-26 against repository HEAD `8c4ae03` on `main`;
 > post-audit hardening at `99d9ad6`, code verification at `ed028d5`, and
 > subsequent docs-only verification records are covered in the audit addendum.
+> Documentation inspection snapshot: 2026-12-27 at clean `main` HEAD
+> `5ff53f78290a3804146831240084c9d2dcc3194c` (`5ff53f7`), 337 tracked files,
+> 29 commits; remote CI run `52060368526` (`CI`, all six jobs) and CodeQL run
+> `52060368511` (both languages) completed `success` on that HEAD (observed via
+> public GitHub API). The 2026-12-27 production-readiness documents (Stages
+> A–L) are uncommitted and add no live external validation; all staging and
+> backup/restore cases remain not executed. A follow-up uncommitted
+> configuration/documentation round implements the owner-approved ARM64
+> staging profile (proxy hops `2`, read-only GitHub App PEM Compose secret,
+> Cloudflare R2 compatibility settings, Caddy/DuckDNS/Oracle plan) documented
+> in
+> [docs/production/ARM64_STAGING_DEPLOYMENT.md]\(docs/production/ARM64_STAGING_DEPLOYMENT.md)
+> and
+> [docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md]\(docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md);
+> no infrastructure, credentials, live validation, commit or deployment was
+> added.
 > This matrix is the row-level classification companion to
-> [docs/production/PHASE_23_INITIAL_AUDIT.md]\(docs/production/PHASE_23_INITIAL_AUDIT.md).
+> [docs/production/PHASE_23_INITIAL_AUDIT.md]\(docs/production/PHASE_23_INITIAL_AUDIT.md)
+> and
+> [docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md]\(docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md).
 > Statuses use only the Phase 23 vocabulary:
 > **VERIFIED COMPLETE**, **IMPLEMENTED — LIVE VERIFICATION PENDING**,
 > **CONFIGURATION REQUIRED**, **INFRASTRUCTURE REQUIRED**,
-> **ENGINEERING REQUIRED**, **OWNER DECISION REQUIRED**, **BLOCKED**.
+> **ENGINEERING REQUIRED**, **OWNER DECISION REQUIRED**.

 The initial read-only audit changed no source code, configuration, migration,
 Dockerfile, workflow, deployment setting, secret or environment value. Local
@@ -28,25 +47,35 @@ CodeQL run `51989046835` (both languages successful); code-verification HEAD
 `ed028d5` also passed CI run `52059732849` (all six jobs) and CodeQL run
 `52059732806`, and docs-only verification commit `292fece` passed CI run
 `52060133094` and CodeQL run `52060133098`.
-Dependency-review execution was observed on Dependabot pull-request runs and
-failed because the public repository page reports **Dependency graph is
-disabled**.
+Historical 2026-12-26 observation: dependency-review failed on Dependabot
+pull-request runs because the public repository page then reported
+**Dependency graph is disabled**. **2026-12-27 reconciliation:** the repository
+owner reports Dependency graph, Dependabot alerts/security updates, secret
+scanning/push protection (where available) and `main` branch protection
+requiring the six CI checks with force pushes/deletion blocked are now enabled.
+Independent public evidence corroborates Dependency graph is enabled (public
+`/dependency-graph/sbom` now returns `200` SPDX JSON and dependency-graph update
+runs `52064264748`/`52065050045` completed `success` on `main`); branch
+protection/required checks and the remaining security toggles are owner-reported
+only because unauthenticated branch-protection/security APIs are not readable
+without repository-admin access, and no post-enablement PR CI run has yet
+confirmed dependency review passes.

 | Area | Status | Evidence | Remaining Work | Dependency | Acceptance Criteria |
 |---|---|---|---|---|---|
 | Repository state and version control | VERIFIED COMPLETE | `main...origin/main` clean and aligned; code-verification snapshot `ed028d5` (337 tracked files, 27 commits; initial audit at `8c4ae03`) passed CI run `52059732849` with all six jobs and CodeQL run `52059732806`; docs-only follow-up `292fece` also passed CI run `52060133094` and CodeQL run `52060133098` | None | None | Clean worktree, local and remote HEAD identical, documented green CI on HEAD |
 | Architecture structure and documentation | VERIFIED COMPLETE | Inspected modular monolith layout (`backend/app/{api,core,db,models,repositories,schemas,security,services,storage,orchestration}`), worker/SPA split, ADRs and `docs/architecture/overview.md`; backend 94 source files type-checked; docs quality tests pass in the suite | Optional `import-linter` boundary enforcement remains a continuous improvement, not a release requirement | None for current modular monolith | Architecture and module boundaries documented and matched by inspected code; tests/type checks pass |
-| Configuration and secret-safe settings contract | VERIFIED COMPLETE | `.env.example` documents all variables; Pydantic settings validation rejects debug/weak/missing production values, hides inputs in errors and treats secret fields as `SecretStr`; `.env` is ignored and was not read or printed during this audit | None for the code contract | None | Production startup fails closed on missing/weak required values and secrets are redacted from errors/logs |
-| Production environment values and secret injection | CONFIGURATION REQUIRED | Local `.env` exists but is ignored and development-only; no production OAuth/App/webhook/S3/host values are provisioned; `.env.production` baseline is a `0600` host file | Populate owner-controlled `.env.production` or approved secret store with production values for `ENVIRONMENT`, `ORCHESTRATION_BACKEND`, `SECRET_KEY`, DB/Redis passwords, `APP_DB_USER`/`APP_DB_PASSWORD`, `FRONTEND_URL`, `GITHUB_OAUTH_REDIRECT_URI`, OAuth/App/webhook and storage settings; never paste values into chat or commits | Owner-supplied environment values and staging/production host | Production config validates at API/worker startup, no secret appears in logs/process output/committed files |
+| Configuration and secret-safe settings contract | VERIFIED COMPLETE | `.env.example` documents all variables; Pydantic settings validation rejects debug/weak/missing production values, hides inputs in errors and treats secret fields as `SecretStr`; GitHub App credentials remain optional (PEM path is not read when `GITHUB_APP_ID` is unset, including `migrate`; empty/whitespace PEM files fail closed when `GITHUB_APP_ID` is set); `.env` is ignored and was not read or printed during this audit | None for the code contract | None | Production startup fails closed on missing/weak required values and secrets are redacted from errors/logs |
+| Production environment values and secret injection | CONFIGURATION REQUIRED | Local `.env` exists but is ignored and development-only; no production OAuth/App/webhook/R2/host values are provisioned; `.env.production` baseline is a `0600` host file; read-only file-backed Compose secret for the GitHub App PEM (`GITHUB_APP_PRIVATE_KEY_FILE` → `/run/secrets/github_app.pem` for `migrate`/`api`/`worker`/`beat`) is implemented in `docker-compose.prod.yml` (uncommitted); all four services run as uid/gid `10001:10001` and Compose ignores `uid`/`gid`/`mode` for file-backed secrets, so host ownership `10001:10001` + mode `0400` on standard Linux rootful Docker (mapped host uid/gid under rootless/userns-remap) is documented; full placeholder variable contract, validation notes and rotation reminders documented in [docs/production/STAGING_SECRETS_CHECKLIST.md]\(docs/production/STAGING_SECRETS_CHECKLIST.md) and [docs/production/ARM64_STAGING_DEPLOYMENT.md]\(docs/production/ARM64_STAGING_DEPLOYMENT.md) | Populate owner-controlled `.env.production`/host PEM with production values for `ENVIRONMENT`, `ORCHESTRATION_BACKEND`, `SECRET_KEY`, DB/Redis passwords, `APP_DB_USER`/`APP_DB_PASSWORD`, `FRONTEND_URL`, `GITHUB_OAUTH_REDIRECT_URI`, OAuth/App/webhook and R2 storage settings; place real host PEM outside repo owned `10001:10001` mode `0400` (standard Linux rootful Docker; mapped host uid/gid for rootless/userns-remap) when GitHub App is enabled, or a zero-byte empty non-secret host placeholder with the same ownership/mode if intentionally disabled; never paste values into chat or commits | Owner-supplied environment values and staging/production host | Production config validates at API/worker startup, no secret appears in logs/process output/committed files |
 | Dependency lockfiles and reproducible builds | VERIFIED COMPLETE | `backend/uv.lock` and frontend lockfile drive `uv sync --frozen`/`npm ci` in CI; CI builds/scans succeed on HEAD | None | None | CI installs from locked manifests and fails on lock drift |
 | Database schema, migrations and tenancy | VERIFIED COMPLETE | 21 tables across models; Alembic chain ends at head `8b6f4c2a91d3` (6 revisions); `uv run alembic check` reported no pending upgrade operations; database integration tests passed in the 562-test suite | None | None | `alembic upgrade head` is clean, no autogenerate drift, tenant-scoped queries covered by tests |
-| Authentication: GitHub OAuth login and session lifecycle | IMPLEMENTED — LIVE VERIFICATION PENDING | OAuth routes, state cookie, token encryption, server-side hashed sessions and logout exist; integration tests use injected fake HTTP transports; Playwright verifies unauthenticated redirect/login entry with seeded sessions; no real GitHub OAuth app credentials were exercised | Create GitHub OAuth App, set `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`, `GITHUB_OAUTH_REDIRECT_URI`, `FRONTEND_URL`, `SECRET_KEY`; validate real login/callback/logout on staging HTTPS origin | Owner-created OAuth App credentials and staging HTTPS URL | Real GitHub user logs in and out; session cookie is `HttpOnly`/`Secure`/`SameSite=Lax`; OAuth token encrypted at rest; no token leakage |
+| Authentication: GitHub OAuth login and session lifecycle | IMPLEMENTED — LIVE VERIFICATION PENDING | OAuth routes, state cookie, token encryption, server-side hashed sessions and logout exist; integration tests use injected fake HTTP transports; Playwright verifies unauthenticated redirect/login entry with seeded sessions; no real GitHub OAuth app credentials were exercised; setup/verification procedure in [docs/production/GITHUB_APP_SETUP.md]\(docs/production/GITHUB_APP_SETUP.md) and T1 in [docs/production/STAGING_INTEGRATION_TEST_PLAN.md]\(docs/production/STAGING_INTEGRATION_TEST_PLAN.md) | Create GitHub OAuth App, set `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`, `GITHUB_OAUTH_REDIRECT_URI`, `FRONTEND_URL`, `SECRET_KEY`; validate real login/callback/logout on staging HTTPS origin | Owner-created OAuth App credentials and staging HTTPS URL | Real GitHub user logs in and out; session cookie is `HttpOnly`/`Secure`/`SameSite=Lax`; OAuth token encrypted at rest; no token leakage |
 | Session and CSRF protection | VERIFIED COMPLETE | Hashed opaque session rows; state/CSRF HMAC bound to session; middleware rejects unsafe cookie-authenticated requests without header; backend tests and Playwright E2E verify CSRF header and no auth/CSRF data in web storage | None | None | Unsafe requests require valid per-session CSRF token; cookies are HttpOnly; auth data never stored in browser storage |
 | Authorization, RBAC and tenant isolation | VERIFIED COMPLETE | `require_organization_role` and tenant-scoped repository lookups; role policies for owner/admin/developer/viewer; integration tests for RBAC/tenancy/404 existence hiding; Playwright viewer/developer flows; full backend suite passed | None | None | Non-members receive 404; role-gated mutations return 403 independently of UI; tenant boundaries covered by tests |
-| GitHub App installation, token and repository sync | IMPLEMENTED — LIVE VERIFICATION PENDING | App JWT signing, installation token cache, pagination bounds, retry/rate-limit handling and install callback ownership checks are implemented and tested with fakes; no real GitHub App exists locally | Create GitHub App with read-only Actions/Metadata access and required events, configure `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, private key (`GITHUB_APP_PRIVATE_KEY_PATH` preferable), callback/setup URL and webhook secret; run install/sync/uninstall against a staging test installation | Owner-created GitHub App credentials and public HTTPS staging URL | Real installation links only to authorized organization, repositories sync accurately, tokens stay server-side, suspend/unlink handled |
-| GitHub webhook ingestion and untrusted payload handling | IMPLEMENTED — LIVE VERIFICATION PENDING | HMAC signature verification, timestamp/body checks, delivery-id idempotency, Pydantic event handling, transactional rollback and bounded rate limits are implemented; integration tests cover signed/unsigned/duplicate/malformed events with fakes; no live GitHub delivery observed | Register webhook URL `https://<host>/api/v1/webhooks/github` and matching `GITHUB_WEBHOOK_SECRET`; enable `installation`, `installation_repositories`, `workflow_run`, `workflow_job` (and `ping`) events; send test deliveries from GitHub and confirm DB/queue/report behavior | Public HTTPS staging endpoint plus GitHub App | Valid signed deliveries accepted; invalid signatures rejected; duplicates idempotent; failed handling observable and safe to retry |
-| Workflow run/job retrieval and GitHub synchronization | IMPLEMENTED — LIVE VERIFICATION PENDING | Pull sync client, pagination caps, bounded fetch settings and redaction-before-storage pipeline are implemented; tests use fake transports; no live GitHub Actions repository sync was run | Sync fixture runs/jobs/logs from a controlled staging repository and verify metadata limits, job mapping, retry behavior and no cross-repository mixing | Live GitHub App installation and staging repository | Run/job metadata and logs match controlled GitHub repository; bounds enforced; suspended/unavailable installations fail safely |
-| Log retrieval, storage and retention (local/S3) | IMPLEMENTED — LIVE VERIFICATION PENDING | Local filesystem storage is covered by unit/integration tests; S3 adapter exists with injected fake client and optional `boto3` extra; key validation, size/line caps, retention metadata and purge task exist; live S3 not tested | For staging/multi-host, provision a bucket (e.g. MinIO/S3 test bucket), set `LOG_STORAGE_BACKEND=s3` and `LOG_S3_*` values, validate save/read/delete, server-side encryption and expiry/purge; local single-host uses shared `log_data` volume | Real S3-compatible bucket, credentials, region and encryption policy | Redacted logs persist/read/delete on real object storage; DB stores metadata only; retention purge works; no raw logs in PostgreSQL |
+| GitHub App installation, token and repository sync | IMPLEMENTED — LIVE VERIFICATION PENDING | App JWT signing, installation token cache, pagination bounds, retry/rate-limit handling and install callback ownership checks are implemented and tested with fakes; no real GitHub App exists locally; setup/permissions/URLs in [docs/production/GITHUB_APP_SETUP.md]\(docs/production/GITHUB_APP_SETUP.md) and T2 in [docs/production/STAGING_INTEGRATION_TEST_PLAN.md]\(docs/production/STAGING_INTEGRATION_TEST_PLAN.md); production Compose now mounts a read-only GitHub App PEM Compose secret at `/run/secrets/github_app.pem` for `migrate`/`api`/`worker`/`beat` (uncommitted; host source `GITHUB_APP_PRIVATE_KEY_FILE`, default `/etc/cifi/github_app.pem`) | Create GitHub App with read-only Actions/Metadata access and required events, configure `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, host PEM at `GITHUB_APP_PRIVATE_KEY_FILE` with `GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem`, callback/setup URL and webhook secret; run install/sync/uninstall against a staging test installation | Owner-created GitHub App credentials and public HTTPS staging URL | Real installation links only to authorized organization, repositories sync accurately, tokens stay server-side, suspend/unlink handled |
+| GitHub webhook ingestion and untrusted payload handling | IMPLEMENTED — LIVE VERIFICATION PENDING | HMAC signature verification, timestamp/body checks, delivery-id idempotency, Pydantic event handling, transactional rollback and bounded rate limits are implemented; integration tests cover signed/unsigned/duplicate/malformed events with fakes; no live GitHub delivery observed; setup/verification steps in [docs/production/GITHUB_APP_SETUP.md]\(docs/production/GITHUB_APP_SETUP.md) and T3 in [docs/production/STAGING_INTEGRATION_TEST_PLAN.md]\(docs/production/STAGING_INTEGRATION_TEST_PLAN.md) | Register webhook URL `https://<host>/api/v1/webhooks/github` and matching `GITHUB_WEBHOOK_SECRET`; enable `installation`, `installation_repositories`, `workflow_run`, `workflow_job` (and `ping`) events; send test deliveries from GitHub and confirm DB/queue/report behavior | Public HTTPS staging endpoint plus GitHub App | Valid signed deliveries accepted; invalid signatures rejected; duplicates idempotent; failed handling observable and safe to retry |
+| Workflow run/job retrieval and GitHub synchronization | IMPLEMENTED — LIVE VERIFICATION PENDING | Pull sync client, pagination caps, bounded fetch settings and redaction-before-storage pipeline are implemented; tests use fake transports; no live GitHub Actions repository sync was run; T4 in [docs/production/STAGING_INTEGRATION_TEST_PLAN.md]\(docs/production/STAGING_INTEGRATION_TEST_PLAN.md) | Sync fixture runs/jobs/logs from a controlled staging repository and verify metadata limits, job mapping, retry behavior and no cross-repository mixing | Live GitHub App installation and staging repository | Run/job metadata and logs match controlled GitHub repository; bounds enforced; suspended/unavailable installations fail safely |
+| Log retrieval, storage and retention (local/S3) | IMPLEMENTED — LIVE VERIFICATION PENDING | Local filesystem storage is covered by unit/integration tests; S3 adapter exists with injected fake client and optional `boto3` extra; key validation, size/line caps, retention metadata and purge task exist; owner approved private Cloudflare R2 bucket and R2 compatibility settings (`LOG_S3_SERVER_SIDE_ENCRYPTION=false`, AWS SDK checksum `when_required`) are documented/passed with AWS S3/MinIO defaults preserved; live R2/S3 not tested; adapter behavior/limits and real-bucket verification procedure in [docs/production/S3_STORAGE_SETUP.md]\(docs/production/S3_STORAGE_SETUP.md) and [docs/production/ARM64_STAGING_DEPLOYMENT.md]\(docs/production/ARM64_STAGING_DEPLOYMENT.md) | Provision owner-approved private Cloudflare R2 bucket and scoped API token, set `LOG_STORAGE_BACKEND=s3` and R2 `LOG_S3_*`/checksum values, validate save/read/delete/purge with pinned botocore; preserve AWS S3/MinIO defaults | Real Cloudflare R2 bucket, credentials, endpoint/account ID and private-bucket policy | Redacted logs persist/read/delete on real object storage; DB stores metadata only; retention purge works; no raw logs in PostgreSQL |
 | Log redaction and untrusted log rendering | VERIFIED COMPLETE | Pattern-based redaction plus control-sequence stripping and size limits run before storage; redaction/log-storage tests pass; Playwright verifies hostile HTML/script log text renders as literal text with no execution | Continue evolving redaction patterns for new secret shapes; document residual pattern-based risk | None for current release baseline | No raw secret shapes persisted or returned; untrusted log content cannot execute in browser; residual risk documented |
 | Log normalization and parsing | VERIFIED COMPLETE | Deterministic parser with bounded line/char limits and timestamp/error signal extraction; unit/integration tests and Playwright log-analysis flow pass; on-demand parsing bounded | Optional persisted parse output remains a continuous improvement; current bounded on-demand behavior documented | None | Parsed signals and excerpts are deterministic, bounded, and derived only from redacted stored logs |
 | Deterministic failure classification | VERIFIED COMPLETE | Deterministic classification engine and ranked `failure_classifications`; unit, integration and Playwright report tests pass; CI backend/E2E jobs green on HEAD | None | None | Same inputs produce stable category/confidence/evidence; classification works without external LLM |
@@ -64,47 +93,78 @@ disabled**.
 | Audit retention and owner-role separation | ENGINEERING REQUIRED | No automated audit retention/purge job; migration/owner role still owns `audit_logs` and can modify rows | Implement approved retention job/policy, document immutability boundary, separate owner/migration credentials or add audit triggers | Owner retention policy and DB/DBA design approval | Documented retention enforced, audit rows remain tenant-scoped and tamper-resistant, owner-role residual risk explicitly accepted or removed |
 | Frontend SPA and role-gated UX | VERIFIED COMPLETE | React 19/TypeScript/Vite pages for login, repositories, runs, reports/logs, GitHub integration, members; typecheck/lint clean; 12 Vitest tests pass; CI Playwright E2E job success on HEAD | None | None | All documented routes render, role-gated controls match backend permissions, loading/error/empty states covered |
 | Frontend XSS, CSP and security headers | VERIFIED COMPLETE | No `dangerouslySetInnerHTML`; URL allowlists in `frontend/src/lib/security.ts`; hostile log markup Playwright test; nginx CSP/security headers and SPA fallback configuration; deployment config tests pass | Public delivery/TLS verification included in infrastructure row | Staging/ingress for live header check | Browser renders untrusted content as text; CSP/security headers present on live responses; no injection path |
-| Structured redacted logs and request/task correlation | VERIFIED COMPLETE | Pure-ASGI middleware adds request IDs, structured JSON logs in production, bounded redacted fields and Celery task correlation; logging/observability tests pass; docs/ADR-0006 present | Centralized shipping and retention remain a gap below | None for app logging baseline | Logs carry request/task IDs, never include secrets, and remain bounded |
-| Prometheus metrics and `/metrics` protection | VERIFIED COMPLETE | Bounded API metrics at `/metrics`, disabled by default in production, bearer token required when enabled; nginx returns 404 for `/metrics`; metrics/security tests pass; config validation enforces production token | External ingress restriction and multi-process aggregation tracked separately | None for API protection baseline | Metrics endpoint requires bearer token when enabled; production defaults disabled; frontend proxy blocks it |
-| External `/metrics` ingress restriction | CONFIGURATION REQUIRED | nginx blocks `/metrics`; production compose only publishes frontend on loopback `127.0.0.1:8080`; external TLS proxy is not provisioned/configured | Configure external reverse proxy/ingress to deny `/metrics` publicly and scrape API only over trusted internal network | Owner-provided ingress/reverse-proxy configuration | Public `/metrics` returns 404/denied; internal scrape succeeds with bearer token; no token in URLs/logs |
-| Centralized log shipping, tracing, error tracking, alerting and worker metrics | ENGINEERING REQUIRED | Logs are structured/redacted to stdout; no centralized log platform, OpenTelemetry/Sentry integration, alert rules/dashboards or worker HTTP metrics endpoint exists | Choose platform and implement log shipping/retention, tracing, error tracking, alerting and worker job metrics/dashboards; document on-call ownership | Owner platform choice and credentials plus engineering | Logs searchable with retention, traces correlated by request/task id, alerts fire for readiness/job/webhook failures, worker outcomes visible |
+| Structured redacted logs and request/task correlation | VERIFIED COMPLETE | Pure-ASGI middleware adds request IDs, structured JSON logs in production, bounded redacted fields and Celery task correlation; logging/observability tests pass; docs/ADR-0006 present | Centralized shipping and retention remain a gap below; baseline/gaps in [docs/production/OBSERVABILITY_READINESS.md]\(docs/production/OBSERVABILITY_READINESS.md) | None for app logging baseline | Logs carry request/task IDs, never include secrets, and remain bounded |
+| Prometheus metrics and `/metrics` protection | VERIFIED COMPLETE | Bounded API metrics at `/metrics`, disabled by default in production, bearer token required when enabled; nginx returns 404 for `/metrics`; metrics/security tests pass; config validation enforces production token | External ingress restriction and multi-process aggregation tracked separately; verification checklist in [docs/production/OBSERVABILITY_READINESS.md]\(docs/production/OBSERVABILITY_READINESS.md) | None for API protection baseline | Metrics endpoint requires bearer token when enabled; production defaults disabled; frontend proxy blocks it |
+| External `/metrics` ingress restriction | CONFIGURATION REQUIRED | nginx blocks `/metrics`; production compose only publishes frontend on loopback `127.0.0.1:8080`; owner-approved Caddy design denies `/metrics` publicly in [docs/production/ARM64_STAGING_DEPLOYMENT.md]\(docs/production/ARM64_STAGING_DEPLOYMENT.md), but Caddy/TLS ingress is not provisioned/configured | Install/configure host Caddy to deny `/metrics` publicly and scrape API only over trusted internal network | Owner-provided ingress/reverse-proxy configuration | Public `/metrics` returns 404/denied; internal scrape succeeds with bearer token; no token in URLs/logs |
+| Centralized log shipping, tracing, error tracking, alerting and worker metrics | ENGINEERING REQUIRED | Logs are structured/redacted to stdout; no centralized log platform, OpenTelemetry/Sentry integration, alert rules/dashboards or worker HTTP metrics endpoint exists; gap analysis and recommended minimum baseline in [docs/production/OBSERVABILITY_READINESS.md]\(docs/production/OBSERVABILITY_READINESS.md) | Choose platform and implement log shipping/retention, tracing, error tracking, alerting and worker job metrics/dashboards; document on-call ownership | Owner platform choice and credentials plus engineering | Logs searchable with retention, traces correlated by request/task id, alerts fire for readiness/job/webhook failures, worker outcomes visible |
 | Application container hardening | VERIFIED COMPLETE | Backend Python 3.13 multi-stage non-root uid 10001 with pip removed; frontend nginx-unprivileged uid 101; read-only rootfs, `cap_drop: ALL`, `no-new-privileges`; CI container job builds/scans both images and uploads SBOMs; remote run success | Base/service digest pinning tracked separately | None for hardening baseline | Images run non-root/read-only with dropped capabilities; CI scans fail on fixable HIGH/CRITICAL findings and produce SBOMs |
-| Production Compose topology | IMPLEMENTED — LIVE VERIFICATION PENDING | `docker-compose.prod.yml` defines internal PostgreSQL/Redis, one-shot migrate and db-init, hardened api/worker/beat/frontend, loopback frontend port; deployment config tests pass; Phase 19 local smoke is historical and was not re-executed in this audit; no target host deployed | Deploy to approved staging/target host with real production env, verify startup ordering, healthchecks, logs, restart and rollback behavior | Target host, DNS/TLS ingress and owner deployment approval | Stack starts cleanly with real config, migrate/db-init exit 0, readiness passes through nginx, restart/rollback tested and no secrets leak |
+| Production Compose topology | IMPLEMENTED — LIVE VERIFICATION PENDING | `docker-compose.prod.yml` defines internal PostgreSQL/Redis, one-shot migrate and db-init, hardened api/worker/beat/frontend, loopback frontend port; now also sets `RATE_LIMIT_TRUSTED_PROXY_HOPS=2` for the approved Caddy+nginx chain, mounts read-only file-backed GitHub App PEM Compose secret in migrate/api/worker/beat (Compose ignores `uid`/`gid`/`mode`; host ownership `10001:10001` mode `0400` on standard Linux rootful Docker, mapped host uid/gid under rootless/userns-remap), and passes R2 compatibility settings with AWS S3/MinIO defaults preserved (uncommitted); static deployment tests pass; Phase 19 local smoke is historical and was not re-executed; no target host deployed | Deploy natively on the approved Oracle Always Free ARM64 host with real production env/host PEM, Caddy/DuckDNS TLS ingress, verify startup ordering, healthchecks, logs, restart and rollback behavior; options/preconditions/tests in [docs/production/ARM64_STAGING_DEPLOYMENT.md]\(docs/production/ARM64_STAGING_DEPLOYMENT.md), [docs/production/STAGING_DECISION.md]\(docs/production/STAGING_DECISION.md) and [docs/production/STAGING_INTEGRATION_TEST_PLAN.md]\(docs/production/STAGING_INTEGRATION_TEST_PLAN.md) | Target host, DNS/TLS ingress and owner deployment approval | Stack starts cleanly with real config, migrate/db-init exit 0, readiness passes through Caddy/nginx, restart/rollback tested and no secrets leak |
 | Database role separation and least-privilege runtime role | VERIFIED COMPLETE | `infrastructure/postgres/init-runtime-role.sql` grants `cifi_app` runtime DML and revokes audit UPDATE/DELETE/TRUNCATE and schema CREATE; deployment config tests pass; SQL inspected during audit | Verify role probes again on target deployment | Target deployment for runtime re-probe | Runtime role can perform domain DML but cannot alter audit rows, migrate schema or write `alembic_version`; owner role used only for migrations |
-| Backup and restore procedure | VERIFIED COMPLETE | `docs/deployment/RUNBOOK.md` documents backup/restore, rollback, secret rotation and incident procedures; deployment config tests check runbook/ops content | Offsite encryption and automation tracked separately below | None for documented manual procedure | Operator can follow documented backup/restore/rollback steps; restore restores schema/head and smoke checks pass |
-| Automated encrypted offsite backups and restore drills | ENGINEERING REQUIRED | No scheduled encrypted offsite backup automation or periodic restore drill is implemented; manual runbook only | Implement encrypted scheduled backups to approved offsite storage, retention/verification and automated restore-drill evidence | Offsite storage/KMS credentials and owner RPO/RTO policy | Backups run on schedule, are encrypted offsite, restore drill proves recovery within approved RPO/RTO and failures alert |
-| Public host, DNS, TLS, reverse proxy and WAF | INFRASTRUCTURE REQUIRED | Compose publishes only loopback `127.0.0.1:8080`; deployment docs provide a non-provisioned nginx TLS reference; no public DNS/certificate/ingress/WAF exists locally | Provision approved host/domain, TLS certificate/automation, reverse proxy/ingress, HSTS, WAF/DDoS controls and restrict public ports to HTTPS only | Owner-provided infrastructure, domain, certificates and deployment approval | Public HTTPS endpoint works with valid TLS/HSTS, only intended ports exposed, `/metrics` blocked, health/SPA/API behave correctly |
+| Backup and restore procedure | VERIFIED COMPLETE | `docs/deployment/RUNBOOK.md` documents backup/restore, rollback, secret rotation and incident procedures; deployment config tests check runbook/ops content; evidence rule, scenarios, safe manual procedures and drill template in [docs/production/BACKUP_AND_DISASTER_RECOVERY.md]\(docs/production/BACKUP_AND_DISASTER_RECOVERY.md) | Offsite encryption and automation tracked separately below | None for documented manual procedure | Operator can follow documented backup/restore/rollback steps; restore restores schema/head and smoke checks pass |
+| Automated encrypted offsite backups and restore drills | ENGINEERING REQUIRED | No scheduled encrypted offsite backup automation or periodic restore drill is implemented; manual runbook only; gaps/proposed policy/drill template in [docs/production/BACKUP_AND_DISASTER_RECOVERY.md]\(docs/production/BACKUP_AND_DISASTER_RECOVERY.md) | Implement encrypted scheduled backups to approved offsite storage, retention/verification and automated restore-drill evidence | Offsite storage/KMS credentials and owner RPO/RTO policy | Backups run on schedule, are encrypted offsite, restore drill proves recovery within approved RPO/RTO and failures alert |
+| Public host, DNS, TLS, reverse proxy and WAF | INFRASTRUCTURE REQUIRED | Compose publishes only loopback `127.0.0.1:8080`; deployment docs provide a non-provisioned nginx TLS reference; owner approved Oracle Cloud Always Free Ampere A1 ARM64 (2 OCPU/12 GB target, subject to eligibility/capacity), free DuckDNS hostname, host-installed Caddy + Let's Encrypt and public portfolio demo with synthetic data only, documented in [docs/production/ARM64_STAGING_DEPLOYMENT.md]\(docs/production/ARM64_STAGING_DEPLOYMENT.md); no public DNS/certificate/ingress exists locally | Provision approved Oracle ARM64 host, DuckDNS record, host Caddy/Let's Encrypt, HSTS, restrict public ports to 80/443 (SSH owner IP only) and verify `/metrics` denial | Owner-provided infrastructure, DuckDNS hostname, certificates and deployment approval | Public HTTPS endpoint works with valid TLS/HSTS, only intended ports exposed, `/metrics` blocked, health/SPA/API behave correctly; ARM64 runtime validated |
 | Stateful PostgreSQL/Redis container hardening | VERIFIED COMPLETE | Production Compose now sets `read_only: true`, `/tmp` and PostgreSQL socket tmpfs mounts, `cap_drop: ALL` with only the minimum `cap_add` capabilities, and `no-new-privileges:true` for PostgreSQL and Redis; static tests pass and a temporary-env Compose smoke confirmed both containers healthy with `pg_isready` and Redis `PONG` then removed with `down -v` | Add resource limits as part of any multi-host/platform hardening if required | None for single-host Compose baseline | Datastores run read-only with dropped capabilities, remain internal-only, start cleanly and pass health checks |
 | Datastore TLS and Redis ACLs | ENGINEERING REQUIRED | Internal Docker network and password authentication are configured, but PostgreSQL/Redis traffic is not TLS-encrypted and Redis has no ACL users; container hardening above is complete | Enable PostgreSQL TLS and Redis TLS with least-privilege ACL users, manage certificates through the approved secret mechanism, validate migrations/runtime/backup connectivity | Certificate management/secret-store access and engineering approval | Datastore traffic is TLS-encrypted, Redis ACLs are least privilege, and health/backup/restore work with TLS enabled |
-| Secret manager integration | ENGINEERING REQUIRED | Baseline is a host `0600` `.env.production` passed via `env_file`; no secret-manager integration or rotation automation | Select secret manager, inject secrets at runtime as files/env without plaintext long-lived files, implement rotation procedure and verify | Owner secret-manager choice and credentials | Production secrets live in an approved manager, rotate safely without rebuild, no secrets in images/CI/logs/committed files |
+| Secret manager integration | ENGINEERING REQUIRED | Baseline is a host `0600` `.env.production` passed via `env_file` plus a read-only file-backed Compose secret for the GitHub App PEM (`GITHUB_APP_PRIVATE_KEY_FILE` → `/run/secrets/github_app.pem`, uncommitted; host ownership `10001:10001` mode `0400`, Compose ignores `uid`/`gid`/`mode`; rootless/userns-remap uses mapped host uid/gid); no secret-manager integration or rotation automation; rotation/checklist guidance in [docs/production/STAGING_SECRETS_CHECKLIST.md]\(docs/production/STAGING_SECRETS_CHECKLIST.md) | Select secret manager, inject secrets at runtime as files/env without plaintext long-lived files, implement rotation procedure and verify | Owner secret-manager choice and credentials | Production secrets live in an approved manager, rotate safely without rebuild, no secrets in images/CI/logs/committed files |
 | Application and service base-image digest pinning | VERIFIED COMPLETE | Dockerfiles, local/production Compose files and CI service containers now pin tags to `@sha256:` digests (Python 3.13, uv 0.13.9, Node 24, nginx-unprivileged 1.30.6, PostgreSQL 16, Redis 7); static invariant tests pass, both images built locally from the pinned digests, and actionlint passes | None; future digest refreshes go through the normal Dependabot/PR-plus-CI process | Dependabot/PR process for future digest refresh | All production base/service images reference immutable digests and updates pass CI |
-| Registry publishing, image signing/attestation and SBOM attestation | ENGINEERING REQUIRED | CI builds/scans images and uploads CycloneDX SBOM artifacts locally to the run; no registry push, signing, attestation or verification workflow exists | Add registry push on protected refs, immutable digest recording, signing/attestation verification and SBOM retention per policy | Approved registry namespace, OIDC/keyless signing or signing keys, owner policy | Images publish only from protected refs with verifiable signature/attestation, SBOM attached, consumers verify before deploy |
-| Automated CD with approvals and rollback | ENGINEERING REQUIRED | `docs/ci-cd/README.md` marks continuous deployment as Planned; deployment remains manual Compose procedure | Build CD workflow for staging-first deploy, environment approvals, migration job, readiness/smoke checks, same-digest promotion and rollback | Target hosting access, registry/signing, environment approval policy and owner authorization | Protected workflow deploys approved digest to staging, runs checks, promotes only after approval and provides tested rollback |
-| Multi-host, autoscaling and orchestration manifests | ENGINEERING REQUIRED | Reference topology is single-host Compose; local log storage shared volume is single-host; no Kubernetes/ECS/autoscaling manifests or load-test capacity plan exists | Decide whether target needs multi-host; if yes, add orchestration manifests, shared S3 log storage, stateless API/worker scaling, beat singleton strategy and capacity test | Owner infrastructure decision/budget plus live S3 validation | Documented capacity target met with stateless replicas, shared durable storage, single scheduler, tested failover/scaling |
-| Repository branch protection and required checks | CONFIGURATION REQUIRED | Public branch-protection API returned `401` (not verifiable/configured from local unauthenticated tooling); six named CI jobs are green on HEAD and documented in `docs/ci-cd/README.md` | Enable protection on `main` requiring PR review and the six checks: `Workflow lint`, `Backend checks`, `Frontend checks`, `Security scans`, `Container build and scan`, `Playwright E2E`; block force pushes/deletion and optionally enforce admins | Repository-admin access/token or owner UI action | Protection API/UI confirms required checks, PR requirement, no force push/delete; direct push to main blocked |
-| Repository security settings: Dependency graph, Dependabot alerts, secret scanning, push protection | CONFIGURATION REQUIRED | Dependabot config exists and 13 dependency PRs are open; public dependency-graph page explicitly reports **Dependency graph is disabled**, causing dependency-review CI to fail on PRs; security settings for alerts/security updates, secret scanning and push protection are not configured/verifiable without admin access | Enable Dependency graph (required for dependency review), Dependabot alerts/security updates, secret scanning and push protection; verify alerts/rules in repository settings and rerun PR CI | Repository-admin access/token or owner UI action | Dependency graph enabled and dependency review passes; settings show alerts/secret scanning/push protection enabled; test secret push is blocked; Dependabot alerts visible |
+| Registry publishing, image signing/attestation and SBOM attestation | ENGINEERING REQUIRED | CI builds/scans images and uploads CycloneDX SBOM artifacts locally to the run; no registry push, signing, attestation or verification workflow exists; inventory/gaps/recommended strategy in [docs/production/CONTAINER_RELEASE_STRATEGY.md]\(docs/production/CONTAINER_RELEASE_STRATEGY.md) | Add registry push on protected refs, immutable digest recording, signing/attestation verification and SBOM retention per policy | Approved registry namespace, OIDC/keyless signing or signing keys, owner policy | Images publish only from protected refs with verifiable signature/attestation, SBOM attached, consumers verify before deploy |
+| Automated CD with approvals and rollback | ENGINEERING REQUIRED | `docs/ci-cd/README.md` marks continuous deployment as Planned; deployment remains manual Compose procedure; target promotion/approval/rollback strategy and interim path in [docs/production/CONTAINER_RELEASE_STRATEGY.md]\(docs/production/CONTAINER_RELEASE_STRATEGY.md) | Build CD workflow for staging-first deploy, environment approvals, migration job, readiness/smoke checks, same-digest promotion and rollback | Target hosting access, registry/signing, environment approval policy and owner authorization | Protected workflow deploys approved digest to staging, runs checks, promotes only after approval and provides tested rollback |
+| Multi-host, autoscaling and orchestration manifests | ENGINEERING REQUIRED | Reference topology is single-host Compose; local log storage shared volume is single-host; no Kubernetes/ECS/autoscaling manifests or load-test capacity plan exists; staging option/limitations in [docs/production/STAGING_DECISION.md]\(docs/production/STAGING_DECISION.md) and release considerations in [docs/production/CONTAINER_RELEASE_STRATEGY.md]\(docs/production/CONTAINER_RELEASE_STRATEGY.md) | Decide whether target needs multi-host; if yes, add orchestration manifests, shared S3 log storage, stateless API/worker scaling, beat singleton strategy and capacity test | Owner infrastructure decision/budget plus live S3 validation | Documented capacity target met with stateless replicas, shared durable storage, single scheduler, tested failover/scaling |
+| Repository branch protection and required checks | IMPLEMENTED — LIVE VERIFICATION PENDING | **Owner-reported (2026-12-27):** `main` branch protection configured requiring pull requests and the six checks (`Workflow lint`, `Backend checks`, `Frontend checks`, `Security scans`, `Container build and scan`, `Playwright E2E`), with force pushes and branch deletion blocked. Six named CI jobs are green on HEAD and documented in `docs/ci-cd/README.md`. **Not independently verified:** unauthenticated branch-protection API returns `401 Requires authentication`; no admin token/UI access was used in this review. See [docs/production/DEPENDABOT_REVIEW.md]\(docs/production/DEPENDABOT_REVIEW.md) and [docs/production/STAGING_DECISION.md]\(docs/production/STAGING_DECISION.md) | Independent read-only confirmation with repository-admin access/UI (or redacted owner-provided API output) that the six checks are required, PR review is required, and force pushes/deletion are blocked; verify direct push to `main` is rejected; owner reports no configuration action remaining | Repository-admin access/token for independent verification | Independent verification confirms required checks, PR requirement, no force push/delete; direct push to main blocked; owner-reported configuration recorded (2026-12-27) |
+| Repository security settings: Dependency graph, Dependabot alerts, secret scanning, push protection | IMPLEMENTED — LIVE VERIFICATION PENDING | **Owner-reported (2026-12-27):** Dependency graph, Dependabot alerts/security updates and secret scanning/push protection (where available) enabled. **Independently corroborated:** public `/dependency-graph/sbom` now returns `200` SPDX JSON (216,599 bytes) and dependency-graph update runs `52064264748`/`52065050045` completed `success` (the earlier 2026-12-26 `404`/**disabled** observation is historical). Dependabot alerts/security-update toggles, secret scanning and push protection remain owner-reported (not readable from unauthenticated tooling); 13 open Dependabot PRs still require owner triage; review in [docs/production/DEPENDABOT_REVIEW.md]\(docs/production/DEPENDABOT_REVIEW.md) | Confirm alerts/security updates, secret scanning and push protection in repository settings with admin access; rerun PR CI to confirm dependency review passes; triage/merge the 13 Dependabot PRs separately under owner decision | Repository-admin access/token for read-only confirmation; owner triage/merge authorization | Settings confirmed enabled (Dependency graph independently corroborated; other toggles confirmed via admin UI/API or owner evidence); dependency review passes on PRs; test secret push blocked; Dependabot alerts visible |
 | CodeQL/SARIF integration | VERIFIED COMPLETE | SHA-pinned `.github/workflows/codeql.yml` analyzes Python and JavaScript/TypeScript with `build-mode: none` and a least-privilege `security-events: write` job; static tests and actionlint pass; remote run `51989046835` on `99d9ad6` completed `success` for both `Analyze (python)` and `Analyze (javascript-typescript)` | None; monitor code-scanning alerts through repository security settings | Repository-admin access to view alerts if they are not public | CodeQL analysis runs on push/PR/weekly/manual and uploads/records findings with least-privilege permissions |
-| Dependency-review PR gate | CONFIGURATION REQUIRED | PR-only `actions/dependency-review-action` v5.0.1 step (`fail-on-severity: high`, `show-patched-versions: true`) added to Security scans; static test and actionlint pass; skipped on push as intended, but ran and failed on recent Dependabot pull-request CI runs (e.g. `51989367794`); public dependency-graph page explicitly reports **Dependency graph is disabled** (and `/dependency-graph/sbom` returns `404`) | Repository owner enables Dependency graph in GitHub repository security settings, reruns CI on a pull request and verifies the step succeeds for benign changes and blocks high/critical dependency changes; inspect job logs with admin access if it still fails after enabling | Repository-admin access to enable Dependency graph (security setting) | Dependency graph is enabled, dependency review succeeds on benign PRs, fails PRs introducing high/critical vulnerabilities, and is skipped on push |
+| Dependency-review PR gate | IMPLEMENTED — LIVE VERIFICATION PENDING | PR-only `actions/dependency-review-action` v5.0.1 step (`fail-on-severity: high`, `show-patched-versions: true`) in Security scans; static test and actionlint pass; skipped on push as intended. Failed on 2026-12-26 Dependabot PR run `51989367794` because Dependency graph was then disabled (historical). Owner reports Dependency graph enabled 2026-12-27; public `/dependency-graph/sbom` now returns `200` and graph-update runs succeeded. **Pending:** no pull-request CI run has been observed after enablement, so dependency-review success is not yet independently verified; review in [docs/production/DEPENDABOT_REVIEW.md]\(docs/production/DEPENDABOT_REVIEW.md) | Rerun CI on a benign/Dependabot pull request and confirm dependency review succeeds; verify a high/critical dependency change would fail (admin logs if needed); no Dependency-graph configuration action reported remaining | Post-enablement pull-request CI run | Dependency review succeeds on benign PRs, fails PRs introducing high/critical vulnerabilities, and is skipped on push (post-enablement run observed) |
 | CI pipeline (six jobs, least privilege, pinned Actions) | VERIFIED COMPLETE | `.github/workflows/ci.yml` inspected: `permissions: contents: read`, SHA-pinned Actions, digest-pinned images/scanners, six jobs; remote run `51984333234` on `8c4ae03` and run `51989046889` on `99d9ad6` completed `success` for Workflow lint, Backend checks, Frontend checks, Security scans, Container build and scan, Playwright E2E | None for implemented CI scope | None | All six checks run on push/PR/weekly/manual and pass on main; workflow token read-only |
 | CI security scans (Gitleaks, Semgrep, Bandit, pip-audit, npm audit) | VERIFIED COMPLETE | Remote Security scans and Frontend checks jobs succeeded on HEAD in run `51989046889`; workflow checks out full history for Gitleaks with narrow fixture allowlist; dependency-review step skipped on push as intended; local `npm audit --audit-level=high` found 0 vulnerabilities; local Gitleaks/Semgrep/Bandit/pip-audit binaries absent so not rerun locally | Keep rulesets/allowlist reviewed; repo-level secret scanning/push protection separate; dependency-review PR execution tracked separately | None for CI scan baseline | CI fails on detected secrets, static-analysis findings, Python dependency vulnerabilities or high/critical npm vulnerabilities |
 | Container scanning and CycloneDX SBOM in CI | VERIFIED COMPLETE | Remote Container build and scan job succeeded on HEAD; workflow builds both images, runs Trivy HIGH/CRITICAL image scans, generates CycloneDX SBOMs and uploads artifacts | Signing/attestation and digest pinning tracked separately | None for scan/SBOM baseline | CI fails on fixable HIGH/CRITICAL image findings and publishes inspectable backend/frontend SBOM artifacts |
 | Dependabot configuration | VERIFIED COMPLETE | `.github/dependabot.yml` covers uv, npm, github-actions, docker for backend/frontend and docker-compose; scheduled weekly; no auto-merge; 13 open PRs observed via public API | Triage and merge decisions tracked separately | None for configuration | Dependabot opens grouped minor/patch and individual major PRs through normal CI checks |
-| Dependabot PR triage and merging | OWNER DECISION REQUIRED | 13 open Dependabot PRs include major upgrades (Python 3.15, Node 26, PostgreSQL 19, Redis 8, TypeScript 7, jsdom 31, mypy 2.5, pytest-cov 7, uv 0.14, nginx 1.31, cryptography 51, redis client 8.2) plus grouped updates; none merged or auto-merged | Owner/reviewer prioritizes PRs; engineering validates breaking upgrades in coordinated branches and updates Compose/Dockerfiles/lockfiles as needed; merge only with green CI | Owner merge authorization and compatibility review | Approved PRs merged with green all-six-checks CI; rejected/deferred PRs documented; no unvetted major upgrade lands |
+| Dependabot PR triage and merging | OWNER DECISION REQUIRED | 13 open Dependabot PRs include major upgrades (Python 3.15, Node 26, PostgreSQL 19, Redis 8, TypeScript 7, jsdom 31, mypy 2.5, pytest-cov 7, uv 0.14, nginx 1.31, cryptography 51, redis client 8.2) plus grouped updates; none merged or auto-merged; observed diffs, risk notes and triage order in [docs/production/DEPENDABOT_REVIEW.md]\(docs/production/DEPENDABOT_REVIEW.md) | Owner/reviewer prioritizes PRs; engineering validates breaking upgrades in coordinated branches and updates Compose/Dockerfiles/lockfiles as needed; merge only with green CI | Owner merge authorization and compatibility review | Approved PRs merged with green all-six-checks CI; rejected/deferred PRs documented; no unvetted major upgrade lands |
 | Backend/frontend/E2E automated test suite | VERIFIED COMPLETE | Post-audit local: backend `564 passed` (1 known Starlette/httpx deprecation warning, 33.63s); frontend Vitest 3 files/12 tests passed; ruff format/check, mypy 94 files, Alembic check clean; remote Playwright E2E and all other CI jobs succeeded on `99d9ad6` (4 specs in repo) | Optional coverage threshold enforcement separate | None | Test suites pass in local/CI gates; failures block PR/main CI |
 | Coverage measurement and enforcement | ENGINEERING REQUIRED | `pytest-cov` is a dev dependency, but CI does not run coverage reporting or enforce a threshold; no coverage baseline/gate is recorded in the workflow | Agree coverage scope/targets (backend/frontend/E2E), add reporting and threshold enforcement without slowing CI unreasonably | Engineering effort and owner quality-gate decision | Coverage measured per component, baseline documented and CI fails below approved thresholds or publishes trend |
-| Live authenticated E2E on deployed staging/production Compose | IMPLEMENTED — LIVE VERIFICATION PENDING | Playwright E2E runs against an isolated seeded stack locally/CI; Phase 19 historical smoke covered production Compose unauthenticated login/CSP only; full authenticated suite and real GitHub flows have not run on a deployed target stack | Deploy staging with real GitHub OAuth/App/webhook + S3/host config, seed or create a controlled account/repository, run authenticated end-to-end flows including login, sync, logs, investigation worker, report and sign-out | Staging deployment, real OAuth/App credentials, controlled GitHub repository | Full critical journey passes on deployed stack with real GitHub; CI/CD promotion gate uses same evidence |
-| Documentation, deployment guide, runbook and API docs | VERIFIED COMPLETE | README, CONTRIBUTING, SECURITY, CHANGELOG, architecture/ADR, API OpenAPI snapshot, security architecture/threat model, deployment README/RUNBOOK and CI docs exist; docs quality tests pass and links/fences verified by suite | Phase 23 final release documentation/recommendation remains in Group F after validation | Milestone 23.6 | Docs accurately reflect verified deployment/operations and contain no secret values or stale claims |
-| License selection | OWNER DECISION REQUIRED | Repository has no `LICENSE` file; remote GitHub API reports `license: null`; README documents all rights reserved until a license is chosen | Owner selects license (or explicit proprietary terms), adds `LICENSE` and updates README/package metadata/contribution terms | Owner/legal decision | `LICENSE` file and repository metadata present; redistribution/contribution terms unambiguous |
-| Public deployment and paid infrastructure approval | OWNER DECISION REQUIRED | Phase 23 rules prohibit paid infrastructure or public deployment without approval; no public host/DNS/TLS or paid service exists; local Compose only | Owner explicitly approves deployment target scope and budget for any paid services (hosting, registry, secret manager, observability, backups) before provisioning | Owner approval | Written owner approval recorded for target environment/paid services; deployed infrastructure matches approved scope |
+| Live authenticated E2E on deployed staging/production Compose | IMPLEMENTED — LIVE VERIFICATION PENDING | Playwright E2E runs against an isolated seeded stack locally/CI; Phase 19 historical smoke covered production Compose unauthenticated login/CSP only; full authenticated suite and real GitHub flows have not run on a deployed target stack | Deploy staging on approved Oracle ARM64 host with real GitHub OAuth/App/webhook + private Cloudflare R2/Caddy/DuckDNS config, seed or create a controlled account/repository, run authenticated end-to-end flows including login, sync, logs, investigation worker, report and sign-out | Staging deployment, real OAuth/App credentials, controlled GitHub repository | Full critical journey passes on deployed stack with real GitHub; CI/CD promotion gate uses same evidence |
+| Documentation, deployment guide, runbook and API docs | VERIFIED COMPLETE | README, CONTRIBUTING, SECURITY, CHANGELOG, architecture/ADR, API OpenAPI snapshot, security architecture/threat model, deployment README/RUNBOOK and CI docs exist; Phase 23 production-readiness documents (Stages A–L) added 2026-12-27 under `docs/production/`, headed by [docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md]\(docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md); follow-up uncommitted configuration/docs round added [docs/production/ARM64_STAGING_DEPLOYMENT.md]\(docs/production/ARM64_STAGING_DEPLOYMENT.md) and [docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md]\(docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md) and reconciled deployment/security docs with owner decisions; docs quality tests pass and links/fences verified by suite | Owner review/approval and commit/push remain pending; live staging validation evidence and production-hardening updates remain in their respective rows; final recommendation is NOT RELEASE READY / not ready for staging today | Owner approval and live validation evidence | Docs accurately reflect verified deployment/operations, contain no secret values or stale claims, and are backed by observed evidence where claimed |
+| License selection | OWNER DECISION REQUIRED | Repository has no `LICENSE` file; remote GitHub API reports `license: null`; README documents all rights reserved until a license is chosen; `SECURITY.md` still says open-source; facts/options/dependency metadata/downstream actions in [docs/production/LICENSE_DECISION.md]\(docs/production/LICENSE_DECISION.md) | Owner selects license (or explicit proprietary terms), adds `LICENSE` and updates README/package metadata/contribution terms | Owner/legal decision | `LICENSE` file and repository metadata present; redistribution/contribution terms unambiguous |
+| Public deployment and paid infrastructure approval | OWNER DECISION REQUIRED | Phase 23 rules prohibit paid infrastructure or public deployment without approval; no public host/DNS/TLS or paid service exists; local Compose only; owner approved bounded zero-budget ARM64 staging profile (₹0/month, no purchased domain, Oracle Always Free Ampere A1 ARM64 2 OCPU/12 GB target subject to eligibility/capacity, public portfolio demo, synthetic data only, private Cloudflare R2, free DuckDNS, host Caddy/Let's Encrypt, existing Compose architecture) documented in [docs/production/ARM64_STAGING_DEPLOYMENT.md]\(docs/production/ARM64_STAGING_DEPLOYMENT.md) and [docs/production/STAGING_DECISION.md]\(docs/production/STAGING_DECISION.md) | Owner provisions infrastructure/credentials and explicitly authorizes the public deployment window; any paid service/upgrade remains prohibited without separate approval | Owner provisioning and explicit deployment approval | Written owner approval recorded for target environment/paid services; deployed infrastructure matches approved scope |
 | Workspace parent-repository hygiene | OWNER DECISION REQUIRED | Project repo is nested under the user's home directory, which is itself a git repo; Phase 0 open item recommends ignoring `ci-failure-investigator/` in `~/.gitignore` but edit requires owner approval | Owner approves adding `ci-failure-investigator/` to `~/.gitignore` or otherwise isolates the nested repo from parent staging | Owner approval for home-directory config edit | Parent repo cannot accidentally stage project files; project remains independent repo |
 | Optional external security testing (e.g. Strix/DAST) | OWNER DECISION REQUIRED | `.agents`/skills policy notes `api-security-testing`/Strix requires Docker, an LLM key and explicit approval; not installed or run in this audit | Owner decides whether to approve an external/active security assessment (scope, tool, credentials, environment) after baseline validation | Owner approval, isolated test environment and provider credentials if used | Approved security assessment completed with findings triaged and no production disruption |

-## Status summary (initial audit)
+## Status summary (post-documentation update)

 The rows above intentionally separate the verified deterministic product core
 from external live integrations, repository-admin configuration, infrastructure
 and owner decisions. No row marked **VERIFIED COMPLETE** claims live validation
 against GitHub, S3, a public TLS endpoint or a repository-admin setting.
-Milestone 23.1 does not issue the final Phase 23 release recommendation; Group F
-must revisit this matrix after Groups B–E and record one of **RELEASE READY**,
-**RELEASE CANDIDATE — EXTERNAL VALIDATION PENDING** or **NOT RELEASE READY**.
+
+Row count after the 2026-12-27 documentation/configuration updates and
+repository-security reconciliation (64 rows total; three rows moved from
+CONFIGURATION REQUIRED to IMPLEMENTED — LIVE VERIFICATION PENDING based on
+owner-reported settings, with Dependency graph independently corroborated):
+**35 VERIFIED COMPLETE**, **10 IMPLEMENTED — LIVE VERIFICATION PENDING**,
+**11 ENGINEERING REQUIRED**, **2 CONFIGURATION REQUIRED**, **1 INFRASTRUCTURE
+REQUIRED**, **5 OWNER DECISION REQUIRED**, **0 BLOCKED** (no row uses BLOCKED;
+the six-status vocabulary is the allowed set).
+
+**Final Phase 23 recommendation: NOT RELEASE READY — not ready for staging
+today.** The deterministic core, CI and single-host Compose baseline are
+verified as far as local/CI/historical evidence allows; the owner-approved
+zero-budget ARM64 configuration/docs changes (proxy hops `2`, read-only PEM
+Compose secret, R2 compatibility settings, Caddy/DuckDNS/Oracle plan) are
+implemented uncommitted and statically tested, but live staging validation
+(real GitHub OAuth login, GitHub App install/sync, signed webhook -> worker ->
+report, live log retrieval, real Cloudflare R2 storage, public
+HTTPS/TLS/ingress via Caddy/DuckDNS, staging backup/restore drill and rollback)
+has not been executed because approved staging infrastructure and credentials
+do not exist yet. Repository settings are owner-reported complete as of
+2026-12-27 (Dependency graph independently corroborated; branch protection,
+required checks and remaining security toggles await independent verification
+and a post-enablement PR dependency-review run), while Dependabot PR triage,
+license, observability, backup RPO/RTO and deployment approvals remain open;
+multiple production-hardening engineering items also remain open. See
+[docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md]\(docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md)
+and
+[docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md]\(docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md)
+(and the final pre-commit review in
+[docs/production/PHASE_23_FINAL_PRECOMMIT_REVIEW.md]\(docs/production/PHASE_23_FINAL_PRECOMMIT_REVIEW.md))
+for the separated coding, owner-action, credential and infrastructure work and
+[docs/production/STAGING_INTEGRATION_TEST_PLAN.md]\(docs/production/STAGING_INTEGRATION_TEST_PLAN.md)
+for the evidence required to promote pending rows.
diff --git a/backend/app/api/deps.py b/backend/app/api/deps.py
index 7489ae1..1bd0c33 100644
--- a/backend/app/api/deps.py
+++ b/backend/app/api/deps.py
@@ -86,8 +86,11 @@ def get_github_app_client(settings: SettingsDep) -> GitHubAppClient:
     never logged). A settings change or restart produces a fresh client.
     """
     app_id = settings.github_app_id
+    if app_id is None:
+        # Do not read the mounted PEM path at all when GitHub App is disabled.
+        raise GitHubAppNotConfiguredError()
     private_key = settings.github_private_key_pem
-    if app_id is None or private_key is None:
+    if private_key is None:
         raise GitHubAppNotConfiguredError()
     return _cached_github_app_client(
         app_id,
diff --git a/backend/app/core/config.py b/backend/app/core/config.py
index a10edf8..8c5ebfc 100644
--- a/backend/app/core/config.py
+++ b/backend/app/core/config.py
@@ -20,6 +20,9 @@ from pathlib import Path
 from typing import Literal
 from urllib.parse import urlsplit

+from cryptography.exceptions import UnsupportedAlgorithm
+from cryptography.hazmat.primitives import serialization
+from cryptography.hazmat.primitives.asymmetric import rsa
 from pydantic import Field, SecretStr, model_validator
 from pydantic_settings import BaseSettings, SettingsConfigDict

@@ -236,8 +239,23 @@ class Settings(BaseSettings):
                 return value
         if self.github_app_private_key_path is not None:
             path = self.github_app_private_key_path
-            if path.is_file():
-                return path.read_text(encoding="utf-8").strip()
+            try:
+                is_file = path.is_file()
+            except OSError:
+                raise ValueError(
+                    "GitHub App private key file is not accessible when GITHUB_APP_ID is set"
+                ) from None
+            if is_file:
+                try:
+                    value = path.read_text(encoding="utf-8").strip()
+                except (OSError, UnicodeDecodeError):
+                    raise ValueError(
+                        "GitHub App private key file is not readable or is not valid UTF-8 "
+                        "when GITHUB_APP_ID is set"
+                    ) from None
+                # An empty/whitespace file (e.g. a non-secret placeholder used
+                # when the GitHub App is disabled) must not satisfy validation.
+                return value or None
         return None

     @property
@@ -288,11 +306,25 @@ class Settings(BaseSettings):
                     "SECRET_KEY must be set to at least 32 characters when "
                     "ENVIRONMENT=production or GitHub OAuth is configured"
                 )
-        if self.github_app_id is not None and self.github_private_key_pem is None:
-            raise ValueError(
-                "GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH is required "
-                "when GITHUB_APP_ID is set"
-            )
+        if self.github_app_id is not None:
+            pem = self.github_private_key_pem
+            if pem is None:
+                raise ValueError(
+                    "GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH must provide "
+                    "a non-empty readable PEM private key when GITHUB_APP_ID is set"
+                )
+            try:
+                private_key = serialization.load_pem_private_key(pem.encode("utf-8"), password=None)
+            except (ValueError, TypeError, UnsupportedAlgorithm, UnicodeEncodeError):
+                raise ValueError(
+                    "GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH must contain "
+                    "a valid PEM-encoded RSA private key when GITHUB_APP_ID is set"
+                ) from None
+            if not isinstance(private_key, rsa.RSAPrivateKey):
+                raise ValueError(
+                    "GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH must contain "
+                    "a valid PEM-encoded RSA private key when GITHUB_APP_ID is set"
+                )
         if not self.github_api_base_url.startswith(
             ("https://", "http://127.0.0.1", "http://localhost")
         ):
diff --git a/backend/tests/unit/test_ci_config.py b/backend/tests/unit/test_ci_config.py
index 6e8b955..ec3cdd5 100644
--- a/backend/tests/unit/test_ci_config.py
+++ b/backend/tests/unit/test_ci_config.py
@@ -191,7 +191,7 @@ def test_ci_docs_document_checks_branch_protection_and_planned_cd() -> None:
     docs = _read(CI_DOCS_PATH)
     for check in REQUIRED_CHECKS:
         assert check in docs, check
-    assert "Branch protection is **Planned" in docs
+    assert "Owner-reported configured (2026-12-27; not independently verified" in docs
     assert "Continuous deployment (Planned)" in docs
     assert "**Planned**" in docs
     assert ".gitleaks.toml" in docs
diff --git a/backend/tests/unit/test_config.py b/backend/tests/unit/test_config.py
index d82c5d7..55abcdd 100644
--- a/backend/tests/unit/test_config.py
+++ b/backend/tests/unit/test_config.py
@@ -2,14 +2,32 @@

 from __future__ import annotations

+from pathlib import Path
+
 import pytest
+from cryptography.hazmat.primitives import serialization
+from cryptography.hazmat.primitives.asymmetric import rsa
 from pydantic import ValidationError

+from app.api.deps import get_github_app_client
 from app.core.config import Settings
+from app.core.exceptions import GitHubAppNotConfiguredError

 VALID_URL = "postgresql+psycopg://cifi:local-test-password@localhost:5432/cifi"


+def _generate_valid_private_key_pem() -> str:
+    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
+    return key.private_bytes(
+        serialization.Encoding.PEM,
+        serialization.PrivateFormat.PKCS8,
+        serialization.NoEncryption(),
+    ).decode("ascii")
+
+
+VALID_PRIVATE_KEY_PEM = _generate_valid_private_key_pem()
+
+
 def test_plain_postgresql_url_is_normalised_to_psycopg() -> None:
     settings = Settings(_env_file=None, database_url="postgresql://u:p@localhost:5432/db")

@@ -74,6 +92,124 @@ def test_github_app_id_requires_private_key() -> None:
         Settings(_env_file=None, database_url=VALID_URL, github_app_id=123)


+def test_github_app_id_rejects_empty_private_key_file(tmp_path: Path) -> None:
+    pem_path = tmp_path / "empty.pem"
+    pem_path.write_text("  \n", encoding="utf-8")
+
+    with pytest.raises(ValidationError):
+        Settings(
+            _env_file=None,
+            database_url=VALID_URL,
+            github_app_id=123,
+            github_app_private_key_path=pem_path,
+        )
+
+
+def test_empty_placeholder_pem_is_safe_when_github_app_disabled(tmp_path: Path) -> None:
+    pem_path = tmp_path / "empty.pem"
+    pem_path.write_text("", encoding="utf-8")
+    settings = Settings(
+        _env_file=None,
+        database_url=VALID_URL,
+        github_app_private_key_path=pem_path,
+    )
+
+    assert settings.github_private_key_pem is None
+    assert settings.github_app_configured is False
+
+
+def test_github_app_id_accepts_valid_private_key_file(tmp_path: Path) -> None:
+    pem_path = tmp_path / "valid.pem"
+    pem_path.write_text(VALID_PRIVATE_KEY_PEM, encoding="utf-8")
+    settings = Settings(
+        _env_file=None,
+        database_url=VALID_URL,
+        github_app_id=123,
+        github_app_private_key_path=pem_path,
+    )
+
+    assert settings.github_app_configured is True
+    assert settings.github_private_key_pem == VALID_PRIVATE_KEY_PEM.strip()
+
+
+def test_github_app_id_rejects_invalid_private_key_content_without_echoing_it(
+    tmp_path: Path,
+) -> None:
+    pem_path = tmp_path / "invalid.pem"
+    pem_path.write_text("not-a-private-key-SECRET-CANARY\n", encoding="utf-8")
+
+    with pytest.raises(ValidationError) as excinfo:
+        Settings(
+            _env_file=None,
+            database_url=VALID_URL,
+            github_app_id=123,
+            github_app_private_key_path=pem_path,
+        )
+
+    message = str(excinfo.value)
+    assert "valid PEM-encoded RSA private key" in message
+    assert "SECRET-CANARY" not in message
+
+
+def test_github_app_id_rejects_unreadable_private_key_file(
+    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
+) -> None:
+    pem_path = tmp_path / "unreadable.pem"
+    pem_path.write_text(VALID_PRIVATE_KEY_PEM, encoding="utf-8")
+
+    def _raise_permission_error(self: Path, *args: object, **kwargs: object) -> str:
+        raise PermissionError("permission denied")
+
+    monkeypatch.setattr(Path, "read_text", _raise_permission_error)
+
+    with pytest.raises(ValidationError) as excinfo:
+        Settings(
+            _env_file=None,
+            database_url=VALID_URL,
+            github_app_id=123,
+            github_app_private_key_path=pem_path,
+        )
+
+    assert "not readable" in str(excinfo.value)
+
+
+def test_disabled_github_app_does_not_parse_invalid_pem_file(tmp_path: Path) -> None:
+    pem_path = tmp_path / "invalid.pem"
+    pem_path.write_text("not-a-private-key\n", encoding="utf-8")
+
+    settings = Settings(
+        _env_file=None,
+        database_url=VALID_URL,
+        github_app_private_key_path=pem_path,
+    )
+
+    assert settings.github_app_configured is False
+
+
+def test_disabled_github_app_does_not_read_or_require_pem_file(
+    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
+) -> None:
+    pem_path = tmp_path / "not-present.pem"
+
+    def _fail_if_read(self: Path) -> bool:
+        raise AssertionError("PEM path must not be read when GITHUB_APP_ID is unset")
+
+    # Production validation must not touch the PEM path when the App is disabled.
+    monkeypatch.setattr(Path, "is_file", _fail_if_read)
+    settings = Settings(
+        _env_file=None,
+        environment="production",
+        database_url=VALID_URL,
+        secret_key="x" * 32,
+        orchestration_backend="celery",
+        redis_url="redis://localhost:6379/0",
+        github_app_private_key_path=pem_path,
+    )
+    assert settings.github_app_configured is False
+    with pytest.raises(GitHubAppNotConfiguredError):
+        get_github_app_client(settings)
+
+
 def test_frontend_url_must_be_http() -> None:
     with pytest.raises(ValidationError):
         Settings(_env_file=None, database_url=VALID_URL, frontend_url="javascript:alert(1)")
@@ -101,7 +237,6 @@ def test_webhook_configured_reflects_secret() -> None:


 def test_production_github_app_requires_webhook_secret() -> None:
-    key = "-----BEGIN RSA PRIVATE KEY-----\nMIIB\n-----END RSA PRIVATE KEY-----"
     with pytest.raises(ValidationError):
         Settings(
             _env_file=None,
@@ -109,7 +244,7 @@ def test_production_github_app_requires_webhook_secret() -> None:
             database_url=VALID_URL,
             secret_key="x" * 32,
             github_app_id=123,
-            github_app_private_key=key,
+            github_app_private_key=VALID_PRIVATE_KEY_PEM,
             orchestration_backend="celery",
             redis_url="redis://localhost:6379/0",
         )
@@ -120,7 +255,7 @@ def test_production_github_app_requires_webhook_secret() -> None:
         database_url=VALID_URL,
         secret_key="x" * 32,
         github_app_id=123,
-        github_app_private_key=key,
+        github_app_private_key=VALID_PRIVATE_KEY_PEM,
         github_webhook_secret="webhook-secret",
         orchestration_backend="celery",
         redis_url="redis://localhost:6379/0",
diff --git a/backend/tests/unit/test_deployment_config.py b/backend/tests/unit/test_deployment_config.py
index d26d259..f4a2052 100644
--- a/backend/tests/unit/test_deployment_config.py
+++ b/backend/tests/unit/test_deployment_config.py
@@ -9,6 +9,7 @@ documented in ``docs/deployment/README.md``.

 from __future__ import annotations

+import re
 from pathlib import Path

 REPO_ROOT = Path(__file__).resolve().parents[3]
@@ -18,6 +19,20 @@ def _read(relative_path: str) -> str:
     return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


+def _compose_service_sections(compose: str) -> dict[str, str]:
+    """Split ``docker-compose.prod.yml`` into two-space-indented service blocks."""
+    matches = list(re.finditer(r"(?m)^  ([a-z][a-z0-9-]*):\n", compose))
+    sections: dict[str, str] = {}
+    for index, match in enumerate(matches):
+        end = matches[index + 1].start() if index + 1 < len(matches) else len(compose)
+        section = compose[match.start() : end]
+        top_level = re.search(r"(?m)^[a-z][a-z0-9-]*:\n", section[len(match.group(0)) :])
+        if top_level:
+            section = section[: len(match.group(0)) + top_level.start()]
+        sections[match.group(1)] = section
+    return sections
+
+
 def test_backend_image_is_locked_non_root_and_excludes_env_files() -> None:
     dockerfile = _read("backend/Dockerfile")
     assert "uv sync --frozen --no-dev --extra s3 --no-install-project" in dockerfile
@@ -126,7 +141,7 @@ def test_prod_compose_uses_least_privilege_runtime_role_and_one_shot_migrations(
     assert "--host postgres" in compose
     assert "ENVIRONMENT: production" in compose
     assert 'RATE_LIMIT_ENABLED: "true"' in compose
-    assert 'RATE_LIMIT_TRUSTED_PROXY_HOPS: "1"' in compose
+    assert 'RATE_LIMIT_TRUSTED_PROXY_HOPS: "2"' in compose
     assert "env_file:\n      - ${APP_ENV_FILE:-.env.production}" in compose
     assert "${APP_ENV_FILE:-.env}\n" not in compose
     # The runtime services must not receive the owner/runtime DB passwords in
@@ -159,6 +174,151 @@ def test_env_example_documents_production_runtime_role() -> None:
     assert "docker-compose.prod.yml" in env_example


+def test_prod_compose_mounts_github_app_pem_secret_read_only() -> None:
+    compose = _read("docker-compose.prod.yml")
+    assert "secrets:\n  github_app_private_key:\n" in compose
+    assert "file: ${GITHUB_APP_PRIVATE_KEY_FILE:-/etc/cifi/github_app.pem}" in compose
+    assert "/etc/cifi/github_app.pem" in compose
+    assert "GITHUB_APP_PRIVATE_KEY_PATH: /run/secrets/github_app.pem" in compose
+    # File-backed Compose secrets are read-only bind mounts; Compose ignores
+    # uid/gid/mode for them, so declarations must not advertise those fields.
+    assert "mode:" not in compose
+    assert "uid:" not in compose
+    assert "gid:" not in compose
+    assert "0444" not in compose
+    assert "Compose ignores" in compose
+    assert "10001:10001" in compose
+    assert "mode 0400" in compose
+
+    sections = _compose_service_sections(compose)
+    mount_block = (
+        "secrets:\n"
+        "      - source: github_app_private_key\n"
+        "        target: /run/secrets/github_app.pem\n"
+    )
+    for service in ("migrate", "api", "worker", "beat"):
+        assert mount_block in sections[service], f"{service} is missing the PEM secret mount"
+        secret_block = sections[service].split("secrets:\n", 1)[1]
+        assert "mode:" not in secret_block
+        assert "uid:" not in secret_block
+        assert "gid:" not in secret_block
+    for service in ("postgres", "redis", "db-init", "frontend"):
+        assert "github_app_private_key" not in sections[service]
+        assert "secrets:" not in sections[service]
+
+
+def test_prod_compose_backend_services_share_verified_non_root_runtime_identity() -> None:
+    dockerfile = _read("backend/Dockerfile")
+    assert "groupadd --gid 10001 cifi" in dockerfile
+    assert "useradd --uid 10001 --gid 10001" in dockerfile
+    assert "USER 10001:10001" in dockerfile
+
+    compose = _read("docker-compose.prod.yml")
+    service_block = compose.split("\nservices:\n", 1)[1].split("\nvolumes:\n", 1)[0]
+    sections = _compose_service_sections(service_block)
+    assert set(sections) == {
+        "postgres",
+        "redis",
+        "migrate",
+        "db-init",
+        "api",
+        "worker",
+        "beat",
+        "frontend",
+    }
+    for service in ("migrate", "api", "worker", "beat"):
+        section = sections[service]
+        assert "user:" not in section
+        assert "entrypoint:" not in section
+        assert "context: ./backend" in section
+        assert "dockerfile: Dockerfile" in section
+    assert 'user: "postgres"' in sections["db-init"]
+
+
+def test_pem_permission_documentation_is_consistent_and_distinguishes_compose_mode() -> None:
+    documents = {
+        "ARM64_STAGING_DEPLOYMENT.md": _read("docs/production/ARM64_STAGING_DEPLOYMENT.md"),
+        "GITHUB_APP_SETUP.md": _read("docs/production/GITHUB_APP_SETUP.md"),
+        "STAGING_SECRETS_CHECKLIST.md": _read("docs/production/STAGING_SECRETS_CHECKLIST.md"),
+        "docs/deployment/README.md": _read("docs/deployment/README.md"),
+        "docs/deployment/RUNBOOK.md": _read("docs/deployment/RUNBOOK.md"),
+    }
+    for name, text in documents.items():
+        lowered = text.lower()
+        assert "10001:10001" in text, f"{name} is missing the verified runtime uid/gid"
+        assert "0400" in text, f"{name} is missing host permission guidance"
+        assert "rootless" in lowered, f"{name} is missing rootless Docker guidance"
+        assert "userns-remap" in lowered or "user-namespace" in lowered, name
+        assert "compose ignores" in lowered or "does not apply" in lowered, name
+        assert "mode" in text, f"{name} is missing Compose mode explanation"
+        assert "0444" not in text, f"{name} still advertises Compose mode 0444"
+        assert "owned by the deployment operator" not in text, name
+
+    combined = "\n".join(documents.values())
+    assert "install -d -o root -g root -m 0700 /etc/cifi" in combined
+    assert "install -o 10001 -g 10001 -m 0400" in combined
+    assert "stat -c '%u:%g %a %n'" in combined
+    assert "GITHUB_APP_ID" in combined
+    assert "zero-byte" in combined
+    assert "does not validate a real GitHub App integration" in combined
+    assert "mapped host" in combined.lower()
+
+    env_example = _read(".env.example")
+    assert "10001:10001" in env_example
+    assert "0400" in env_example
+    assert "Compose ignores" in env_example
+    assert "0444" not in env_example
+    assert "mode:" not in env_example
+
+
+def test_prod_compose_passes_r2_compatibility_settings_with_preserved_defaults() -> None:
+    compose = _read("docker-compose.prod.yml")
+    backend_env = compose.split("x-backend-env: &backend-env\n", 1)[1].split(
+        "\nx-app-database-url:", 1
+    )[0]
+    assert "LOG_S3_SERVER_SIDE_ENCRYPTION: ${LOG_S3_SERVER_SIDE_ENCRYPTION:-true}" in backend_env
+    assert (
+        "AWS_REQUEST_CHECKSUM_CALCULATION: ${AWS_REQUEST_CHECKSUM_CALCULATION:-when_supported}"
+        in backend_env
+    )
+    assert (
+        "AWS_RESPONSE_CHECKSUM_VALIDATION: ${AWS_RESPONSE_CHECKSUM_VALIDATION:-when_supported}"
+        in backend_env
+    )
+    # The application-level default for ordinary AWS S3/MinIO must stay enabled.
+    assert "log_s3_server_side_encryption: bool = True" in _read("backend/app/core/config.py")
+    env_example = _read(".env.example")
+    assert "LOG_S3_SERVER_SIDE_ENCRYPTION=false" in env_example
+    assert "AWS_REQUEST_CHECKSUM_CALCULATION=when_required" in env_example
+    assert "AWS_RESPONSE_CHECKSUM_VALIDATION=when_required" in env_example
+    assert "LOG_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com" in env_example
+    assert "GITHUB_APP_PRIVATE_KEY_FILE=/etc/cifi/github_app.pem" in env_example
+    assert "GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem" in env_example
+    assert "RATE_LIMIT_TRUSTED_PROXY_HOPS=2" in env_example
+
+
+def test_arm64_staging_deployment_doc_covers_required_sections() -> None:
+    document = _read("docs/production/ARM64_STAGING_DEPLOYMENT.md")
+    for heading in (
+        "Deployment architecture",
+        "Owner-approved constraints",
+        "Existing Compose services and network boundaries",
+        "ARM64 static compatibility evidence",
+        "ARM64 runtime verification limitations",
+        "Trusted proxy-hop configuration",
+        "GitHub App PEM secret mounting",
+        "Caddy and DuckDNS configuration plan",
+        "Cloudflare R2 configuration",
+        "Oracle VM prerequisites",
+        "Host-only secrets and environment-variable contract",
+        "First ARM64 deployment procedure",
+        "Validation checklist",
+        "Backup, rollback and teardown procedures",
+        "Remaining blockers and approval gates",
+    ):
+        assert heading in document
+
+
 def test_deployment_docs_exist_and_label_planned_controls() -> None:
     readme = _read("docs/deployment/README.md")
     runbook = _read("docs/deployment/RUNBOOK.md")
diff --git a/backend/tests/unit/test_rate_limit.py b/backend/tests/unit/test_rate_limit.py
index 38215e4..4d745fa 100644
--- a/backend/tests/unit/test_rate_limit.py
+++ b/backend/tests/unit/test_rate_limit.py
@@ -66,6 +66,30 @@ def test_forwarded_for_uses_trusted_hop_position() -> None:
     )


+def test_caddy_plus_nginx_chain_resolves_real_client_ip() -> None:
+    # Internet -> Caddy -> nginx -> FastAPI. Caddy records the real client
+    # address and nginx appends Caddy's loopback peer; with two trusted hops
+    # any client-supplied prefix entries to the left are ignored.
+    forwarded_for = "6.6.6.6, 203.0.113.44, 127.0.0.1"
+    assert (
+        resolve_client_ip(
+            peer_host="172.18.0.5",
+            forwarded_for=forwarded_for,
+            trusted_proxy_hops=2,
+        )
+        == "203.0.113.44"
+    )
+    # A single hop would instead select Caddy's peer address (nginx loopback).
+    assert (
+        resolve_client_ip(
+            peer_host="172.18.0.5",
+            forwarded_for=forwarded_for,
+            trusted_proxy_hops=1,
+        )
+        == "127.0.0.1"
+    )
+
+
 def test_malformed_or_short_forwarded_for_falls_back_to_peer() -> None:
     assert (
         resolve_client_ip(
diff --git a/docker-compose.prod.yml b/docker-compose.prod.yml
index 2ec256c..a58c945 100644
--- a/docker-compose.prod.yml
+++ b/docker-compose.prod.yml
@@ -6,7 +6,8 @@
 #     -f docker-compose.prod.yml up -d --build
 #
 # Topology:
-#   internet/TLS proxy -> frontend (nginx static SPA + /api,/health proxy)
+#   internet -> Caddy (host TLS terminator) -> frontend (nginx static SPA +
+#   /api,/health proxy)
 #                            |
 #                            v
 #                         api (uvicorn) -- postgres, redis
@@ -14,7 +15,8 @@
 #                     worker + beat (Celery) -- postgres, redis, log volume
 #
 # PostgreSQL and Redis are not published on the host. The frontend port is
-# bound to loopback by default; put a TLS-terminating reverse proxy in front.
+# bound to loopback by default; put Caddy (or another TLS-terminating reverse
+# proxy) in front of it. See docs/production/ARM64_STAGING_DEPLOYMENT.md.
 # The migration job runs as the database owner; API/worker/beat use the
 # least-privilege runtime role created by db-init.

@@ -24,10 +26,24 @@ x-backend-env: &backend-env
   ENVIRONMENT: production
   ORCHESTRATION_BACKEND: celery
   RATE_LIMIT_ENABLED: "true"
-  # One trusted proxy hop: the frontend nginx appends the real client address.
-  # Increase only if an additional trusted proxy is placed in front of nginx.
-  RATE_LIMIT_TRUSTED_PROXY_HOPS: "1"
+  # Two trusted proxy hops: host Caddy and frontend nginx both append the
+  # observed client address to X-Forwarded-For (Internet -> Caddy -> nginx ->
+  # FastAPI). Change only if the approved ingress chain changes.
+  RATE_LIMIT_TRUSTED_PROXY_HOPS: "2"
   LOG_STORAGE_LOCAL_ROOT: /var/lib/cifi/logs
+  # Cloudflare R2 compatibility profile (staging). Defaults match the app and
+  # AWS SDK defaults so ordinary AWS S3/MinIO behavior is unchanged; set the
+  # R2 values in .env.production (see docs/production/S3_STORAGE_SETUP.md).
+  LOG_S3_SERVER_SIDE_ENCRYPTION: ${LOG_S3_SERVER_SIDE_ENCRYPTION:-true}
+  AWS_REQUEST_CHECKSUM_CALCULATION: ${AWS_REQUEST_CHECKSUM_CALCULATION:-when_supported}
+  AWS_RESPONSE_CHECKSUM_VALIDATION: ${AWS_RESPONSE_CHECKSUM_VALIDATION:-when_supported}
+  # GitHub App PEM is mounted read-only as a file-backed Compose secret at
+  # /run/secrets/github_app.pem below. Compose ignores `uid`, `gid` and `mode`
+  # for file-backed secrets (bind mounts), so host file ownership/mode are
+  # authoritative: on standard Linux rootful Docker (no userns-remap), own the
+  # host file by container uid/gid 10001:10001 and chmod 0400. See
+  # docs/production/ARM64_STAGING_DEPLOYMENT.md and docs/deployment/README.md.
+  GITHUB_APP_PRIVATE_KEY_PATH: /run/secrets/github_app.pem
   METRICS_ENABLED: ${METRICS_ENABLED:-false}
   METRICS_BEARER_TOKEN: ${METRICS_BEARER_TOKEN:-}

@@ -127,6 +143,7 @@ services:
       ORCHESTRATION_BACKEND: celery
       RATE_LIMIT_ENABLED: "true"
       METRICS_ENABLED: "false"
+      GITHUB_APP_PRIVATE_KEY_PATH: /run/secrets/github_app.pem
       DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-cifi}:${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set}@postgres:5432/${POSTGRES_DB:-cifi}
       REDIS_URL: redis://:${REDIS_PASSWORD:?REDIS_PASSWORD must be set}@redis:6379/0
       POSTGRES_PASSWORD: ""
@@ -138,6 +155,9 @@ services:
         condition: service_healthy
     networks:
       - backend
+    secrets:
+      - source: github_app_private_key
+        target: /run/secrets/github_app.pem
     <<: *hardening
     restart: "no"

@@ -205,6 +225,9 @@ services:
       - edge
     volumes:
       - log_data:/var/lib/cifi/logs
+    secrets:
+      - source: github_app_private_key
+        target: /run/secrets/github_app.pem
     <<: *hardening
     healthcheck:
       test:
@@ -255,6 +278,9 @@ services:
       - backend
     volumes:
       - log_data:/var/lib/cifi/logs
+    secrets:
+      - source: github_app_private_key
+        target: /run/secrets/github_app.pem
     <<: *hardening
     healthcheck:
       test:
@@ -299,6 +325,9 @@ services:
         condition: service_completed_successfully
     networks:
       - backend
+    secrets:
+      - source: github_app_private_key
+        target: /run/secrets/github_app.pem
     <<: *hardening
     restart: unless-stopped

@@ -341,3 +370,19 @@ networks:
     driver: bridge
   edge:
     driver: bridge
+
+secrets:
+  github_app_private_key:
+    # Host-only PEM path supplied via --env-file (.env.production). Keep the
+    # PEM outside the repository. This is a file-backed Compose secret (a
+    # read-only bind mount): Compose does not apply `uid`, `gid` or `mode` to
+    # it, so set host ownership and permissions explicitly. On standard Linux
+    # rootful Docker without userns-remap, own the file by 10001:10001 and use
+    # mode 0400 (see docs/production/ARM64_STAGING_DEPLOYMENT.md section 7;
+    # rootless Docker/userns-remap requires the mapped host uid/gid). Compose
+    # requires the source file to exist when creating containers, even if
+    # GitHub App credentials are intentionally unused. If the App is disabled
+    # (GITHUB_APP_ID unset), a zero-byte empty host placeholder file owned by
+    # 10001:10001 with mode 0400 is safe because the application does not read
+    # the PEM path; when enabled, provide the real GitHub-generated PEM.
+    file: ${GITHUB_APP_PRIVATE_KEY_FILE:-/etc/cifi/github_app.pem}
diff --git a/docs/architecture/overview.md b/docs/architecture/overview.md
index a7afb60..c0cf31a 100644
--- a/docs/architecture/overview.md
+++ b/docs/architecture/overview.md
@@ -235,8 +235,12 @@ The workflow is read-only (`permissions: contents: read`), pins all Actions by
 commit SHA and scanner images by digest, disables checkout credential
 persistence and cancels superseded PR runs. `.github/dependabot.yml` covers
 `uv`, npm, GitHub Actions, Docker and Docker Compose manifests weekly.
-Branch protection/required-check enforcement and automated deployment are
-**Planned**; see [docs/ci-cd/README.md]\(../ci-cd/README.md).
+Branch protection with the six required checks and repository security
+settings are owner-reported configured on `main` (2026-12-27; Dependency graph
+independently corroborated by public `/dependency-graph/sbom` `200`; independent
+verification via admin access and a post-enablement PR CI run pending).
+Automated deployment remains **Planned**; see
+[docs/ci-cd/README.md]\(../ci-cd/README.md).


 ## Final integration validation (Phase 19)
diff --git a/docs/ci-cd/README.md b/docs/ci-cd/README.md
index 223006b..36cdffa 100644
--- a/docs/ci-cd/README.md
+++ b/docs/ci-cd/README.md
@@ -105,22 +105,32 @@ Minor/patch updates are grouped for `uv`, `npm` and `github-actions`; major
 updates open individually. No auto-merge is configured, so every update goes
 through the same CI checks.

-**Planned / requires repository settings:** Dependency graph, Dependabot
+**Repository settings (owner-reported 2026-12-27; not independently verified
+unless noted):** the repository owner reports Dependency graph, Dependabot
 alerts and Dependabot security updates, secret scanning and push protection
-must be enabled in GitHub repository settings. CodeQL analysis/upload
+(where available), and `main` branch protection are enabled. Independent
+public evidence corroborates Dependency graph: `/dependency-graph/sbom` now
+returns `200` SPDX JSON and dependency-graph update runs `52064264748` /
+`52065050045` completed `success` (the 2026-12-26 page/endpoint previously
+reported disabled/`404`). Branch protection/required checks and the other
+security toggles are owner-reported only because unauthenticated GitHub APIs
+cannot read them (`401`). CodeQL analysis/upload
 (`.github/workflows/codeql.yml`) ran successfully remotely for both languages
 on `99d9ad6` (run `51989046835`) and on `ed028d5` (run `52059732806`). The PR
-dependency-review action (Security scans job) is skipped on push as intended,
-but failed on recent Dependabot pull-request runs because the repository's
-public dependency-graph page reports **Dependency graph is disabled**. Enable
-Dependency graph in repository security settings, then rerun PR CI and verify
-that benign PRs pass and high/critical dependency changes are blocked.
+dependency-review action (Security scans job) is skipped on push as intended
+and failed on 2026-12-26 Dependabot pull-request runs while Dependency graph
+was disabled; no post-enablement PR CI run has been observed yet. Rerun PR CI
+and verify that benign PRs pass and high/critical dependency changes are
+blocked.

 ## Branch protection and required checks

-Branch protection is **Planned — not configured by this repository's code or
-verified from local tooling**. The repository owner should enable protection on
-`main` with:
+**Owner-reported configured (2026-12-27; not independently verified from local
+tooling):** the repository owner reports `main` branch protection is configured
+with pull requests required, the six checks below required, and force pushes
+and branch deletion blocked. Unauthenticated tooling cannot read branch
+protection (`401 Requires authentication`), so independent confirmation using
+repository-admin access remains pending. The expected configuration is:

 - require a pull request before merging (approvals as appropriate for the team);
 - require status checks to pass and mark these six checks as required:
@@ -130,8 +140,8 @@ verified from local tooling**. The repository owner should enable protection on
 - block force pushes and branch deletion;
 - optionally include administrators.

-Example (run by someone with admin rights; not run in this phase because no
-admin token/`gh` is available locally):
+Example reference (run by someone with admin rights; not run in this phase
+because no admin token/`gh` is available locally):

 ```bash
 gh api --method PUT repos/OWNER/REPO/branches/main/protection --input - <<'JSON'
@@ -281,8 +291,9 @@ also completed with conclusion **success** and all six jobs successful.
 Dependabot activated immediately after the config landed: its update workflow
 is active and it opened 13 update PRs (major/cross-major updates individually
 plus a grouped backend minor/patch PR); none were auto-merged. Unauthenticated
-tooling cannot read branch protection (`401 Requires authentication`), so
-branch protection/required-check enforcement remains **Planned**, as documented
+tooling cannot read branch protection (`401 Requires authentication`); the
+owner reports branch protection/required-check enforcement configured on
+`main` as of 2026-12-27 (independent verification pending), as documented
 above.

 ### Post-audit hardening update (Phase 23, 2026-12-26)
@@ -297,8 +308,13 @@ above.
   remote CI run `51989046889` succeeded for all six jobs and CodeQL run
   `51989046835` succeeded for both languages on `99d9ad6` (later HEAD
   `ed028d5` passed CI `52059732849` and CodeQL `52059732806`); dependency
-  review was skipped on push as intended but failed on recent Dependabot PR
-  runs because **Dependency graph is disabled** in repository settings.
+  review was skipped on push as intended but failed on 2026-12-26 Dependabot PR
+  runs because **Dependency graph was then disabled** in repository settings.
+  The owner reports dependency graph/security settings and branch protection
+  enabled on 2026-12-27; public `/dependency-graph/sbom` now returns `200`
+  (independent corroboration for dependency graph), while a post-enablement PR
+  CI run and admin-level verification of branch protection/security toggles
+  remain pending.
 - Hardened production `postgres`/`redis` containers in
   `docker-compose.prod.yml` with read-only root filesystems, tmpfs mounts,
   `cap_drop: ALL` plus minimum `cap_add`, and `no-new-privileges`; a
diff --git a/docs/deployment/README.md b/docs/deployment/README.md
index e7dd145..b90d44b 100644
--- a/docs/deployment/README.md
+++ b/docs/deployment/README.md
@@ -6,6 +6,15 @@ host, DNS name or TLS certificate was provisioned or tested in this development
 environment. Multi-host orchestration (Kubernetes/ECS), autoscaling and managed
 PostgreSQL/Redis are out of scope and remain **Planned**.

+Owner-approved staging direction (Phase 23): ₹0/month budget, no purchased
+domain, public portfolio demonstration with synthetic CI data only, Oracle
+Cloud Always Free Ampere A1 ARM64 target (2 OCPUs / 12 GB RAM, subject to
+eligibility and capacity), private Cloudflare R2 log bucket, free DuckDNS
+hostname, and host-installed Caddy with Let's Encrypt in front of the existing
+Compose stack. No infrastructure, DNS, certificate, bucket or credential has
+been provisioned. See
+[ARM64_STAGING_DEPLOYMENT.md]\(../production/ARM64_STAGING_DEPLOYMENT.md).
+
 Operational procedures (updates, rollback, backup/restore, secret rotation,
 incident response) are in [RUNBOOK.md]\(RUNBOOK.md).

@@ -13,9 +22,9 @@ incident response) are in [RUNBOOK.md]\(RUNBOOK.md).

 ```
 Internet
-   │ HTTPS (TLS terminates at your reverse proxy / ingress / load balancer)
+   │ HTTPS (TLS terminates at Caddy on the host; ports 80/443 only)
    ▼
-TLS proxy :443  ── loopback :8080 ──> frontend (nginx-unprivileged, uid 101)
+Caddy :443  ── loopback :8080 ──> frontend (nginx-unprivileged, uid 101)
                                          ├── static SPA + restrictive CSP/security headers
                                          ├── /api/      -> http://api:8000
                                          ├── /health    -> http://api:8000
@@ -26,8 +35,8 @@ TLS proxy :443  ── loopback :8080 ──> frontend (nginx-unprivileged, uid
                                   api (uvicorn, uid 10001) ──> postgres:5432 (internal network only)
                                                 │            └──> redis:6379 (internal network only)
                                                 ├──> GitHub API / OAuth / webhook (outbound HTTPS)
-                                                └──> log_data volume (or S3-compatible storage)
-worker (Celery, uid 10001) ──> postgres, redis, log_data, GitHub API
+                                                └──> private Cloudflare R2 bucket (staging profile)
+worker (Celery, uid 10001) ──> postgres, redis, R2/log volume, GitHub API
 beat   (Celery beat, uid 10001, single instance) ──> postgres, redis
 migrate (one-shot, DB owner) ──> alembic upgrade head
 db-init (one-shot, psql as postgres superuser) ──> least-privilege cifi_app role + grants
@@ -35,7 +44,8 @@ db-init (one-shot, psql as postgres superuser) ──> least-privilege cifi_app

 Only the frontend port is published, and it is bound to `127.0.0.1` by default.
 PostgreSQL and Redis publish no host ports. The API is only reachable from the
-`edge`/`backend` Docker networks.
+`edge`/`backend` Docker networks. `Caddy` is host-installed and proxies
+`https://<staging-subdomain>.duckdns.org` to `127.0.0.1:8080`.

 ## Assets

@@ -44,7 +54,7 @@ PostgreSQL and Redis publish no host ports. The API is only reachable from the
 | `backend/Dockerfile` | Multi-stage image for API, worker, beat and migrations. `uv sync --frozen --no-dev --extra s3` from `uv.lock`; runtime is `python:3.13-slim-bookworm`, non-root uid `10001`, no build tools, and `pip` plus its vendored packages are removed (the runtime only executes the pre-built `.venv`). Runnable with a read-only root filesystem. |
 | `frontend/Dockerfile` | Builds the Vite SPA with `node:24-alpine` (`npm ci`) and serves `dist/` with `nginxinc/nginx-unprivileged:1.30.6-alpine` (uid `101`, port `8080`). Unused nginx modules (`xslt`, `geoip`, `image-filter`, `njs`) are removed, nginx is unpinned from the APK world file and `apk upgrade --no-cache` applies current Alpine security updates at build time (nginx 1.30.9 in the verified image). |
 | `frontend/nginx.conf` | Static SPA fallback, same-origin `/api` and `/health` reverse proxy, CSP and security headers, `/metrics` denial, upload cap `1m`. |
-| `docker-compose.prod.yml` | Production-style stack: `postgres`, `redis`, `migrate`, `db-init`, `api`, `worker`, `beat`, `frontend`. App containers use `read_only: true`, `tmpfs: [/tmp]`, `cap_drop: [ALL]` and `no-new-privileges:true`; no Docker socket or host bind mounts are used. |
+| `docker-compose.prod.yml` | Production-style stack: `postgres`, `redis`, `migrate`, `db-init`, `api`, `worker`, `beat`, `frontend`. App containers use `read_only: true`, `tmpfs: [/tmp]`, `cap_drop: [ALL]` and `no-new-privileges:true`; no Docker socket or arbitrary host bind mounts are used. The only host file mount is the read-only file-backed Compose secret for the GitHub App PEM (`GITHUB_APP_PRIVATE_KEY_FILE`, default `/etc/cifi/github_app.pem`) at `/run/secrets/github_app.pem` in `migrate`, `api`, `worker` and `beat`; file-backed Compose secrets are bind mounts and Compose ignores their `uid`/`gid`/`mode`, so host ownership/mode apply (see below). |
 | `infrastructure/postgres/init-runtime-role.sql` | Creates/updates the `cifi_app` login role and grants DML only; revokes DDL on `public`, `alembic_version` writes and `audit_logs` UPDATE/DELETE/TRUNCATE. |
 | `docker-compose.yml` | Unchanged local-development stack (PostgreSQL + Redis bound to loopback only). |
 | `.env.example` | Documents local and production variables; copy to `.env.production`, never commit. |
@@ -72,11 +82,11 @@ fails closed if required values are missing or weak):
 | `ORCHESTRATION_BACKEND=celery` | Required in production; the API rejects inline mode. Compose also injects `DATABASE_URL` and `REDIS_URL` for containers, overriding localhost values. |
 | `FRONTEND_URL` / `GITHUB_OAUTH_REDIRECT_URI` | Set to your public HTTPS origin, e.g. `https://app.example.com` and `https://app.example.com/api/v1/auth/github/callback`. Register the callback on the GitHub OAuth App. |
 | `GITHUB_OAUTH_CLIENT_ID` / `GITHUB_OAUTH_CLIENT_SECRET` | GitHub OAuth App credentials. Without them login endpoints return `503 oauth_not_configured`. |
-| `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY` (or `_PATH`), `GITHUB_WEBHOOK_SECRET` | GitHub App credentials and webhook secret. Mount the PEM as a read-only secret file and use `GITHUB_APP_PRIVATE_KEY_PATH` where possible. |
+| `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY_PATH`, `GITHUB_WEBHOOK_SECRET` | GitHub App credentials and webhook secret. Production Compose mounts the host PEM read-only at `/run/secrets/github_app.pem` using the host-only `GITHUB_APP_PRIVATE_KEY_FILE` (default `/etc/cifi/github_app.pem`) and sets `GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem` for `migrate`, `api`, `worker` and `beat`. All four services run as uid/gid `10001:10001`; Compose ignores `uid`, `gid` and `mode` for file-backed secrets, so on standard Linux rootful Docker (no userns-remap) own the host PEM by `10001:10001` with mode `0400` (see below; rootless/userns-remap requires mapped host uid/gid). Keep the PEM outside the repository and image. Leave GitHub App variables unset to keep installation endpoints disabled (503): the PEM path is not read/parsed when `GITHUB_APP_ID` is unset, and Compose still requires the host source file at `up`, for which a zero-byte empty non-secret placeholder file (owned `10001:10001`, mode `0400`, outside repo) is safe; it does not validate a real GitHub App integration. Missing, unreadable, empty/whitespace or invalid PEM content fails startup validation when `GITHUB_APP_ID` is set. Inline `GITHUB_APP_PRIVATE_KEY` remains an alternative for non-Compose runs. |
 | `CORS_ALLOW_ORIGINS=[]` | Keep empty for the same-origin nginx deployment. Only add origins if the API is served from a different origin. |
 | `RATE_LIMIT_ENABLED=true` | Production rejects `false`. |
-| `RATE_LIMIT_TRUSTED_PROXY_HOPS=1` | Compose sets `1` because frontend nginx appends the client address to `X-Forwarded-For`. If you add another trusted TLS proxy in front of nginx, update this to match exactly (never trust arbitrary client-supplied headers). |
-| `LOG_STORAGE_BACKEND=local` + `LOG_STORAGE_LOCAL_ROOT=/var/lib/cifi/logs` | Default Compose setup shares the `log_data` volume between API and worker. Use `s3` for multi-host deployments or durable external storage; the image includes the S3 extra. |
+| `RATE_LIMIT_TRUSTED_PROXY_HOPS=2` | Compose sets `2` for the approved `Internet → Caddy → nginx → FastAPI` chain because both Caddy and frontend nginx append the observed client address to `X-Forwarded-For`. Change only if the approved ingress chain changes; never trust arbitrary client-supplied headers. |
+| `LOG_STORAGE_BACKEND=s3` + `LOG_S3_*` | Owner-approved staging profile uses a private Cloudflare R2 bucket (`LOG_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com`, `LOG_S3_REGION=auto`, `LOG_S3_SERVER_SIDE_ENCRYPTION=false`, `AWS_REQUEST_CHECKSUM_CALCULATION=when_required`, `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required`). The app default (`LOG_S3_SERVER_SIDE_ENCRYPTION=true`) is unchanged for AWS S3/MinIO. See [S3_STORAGE_SETUP.md]\(../production/S3_STORAGE_SETUP.md). |
 | `METRICS_ENABLED=false` (default) | Keep disabled unless scraping is configured. If enabled, `METRICS_BEARER_TOKEN` (16-256 chars) is required and `/metrics` must be scraped on the internal network only. |
 | `DOCS_ENABLED=false` | Default in production. Leave disabled unless you intentionally expose API docs. |

@@ -88,6 +98,62 @@ passed to containers via `env_file`; it is never baked into images (both
 Swarm secret / orchestrator secret store is **Planned**; the baseline is a
 `0600` file on the host.

+### GitHub App PEM host ownership and permissions
+
+`backend/Dockerfile` ends with `USER 10001:10001`; `migrate`, `api`, `worker`
+and `beat` share that image and have no Compose `user:` override, so all four
+run as uid/gid `10001:10001`. Compose file-backed secrets are read-only bind
+mounts: Compose ignores `uid`, `gid` and `mode` for them (those attributes are
+not specified in `docker-compose.prod.yml`), so host file ownership/mode are
+authoritative. Do not make a real private key world-readable.
+
+For standard Linux rootful Docker without `userns-remap`:
+
+```bash
+# Secure host directory outside the repository
+sudo install -d -o root -g root -m 0700 /etc/cifi
+
+# GitHub App enabled: install real PEM without printing it, then remove source
+sudo install -o 10001 -g 10001 -m 0400 /secure/path/github-app.pem /etc/cifi/github_app.pem
+rm -f /secure/path/github-app.pem
+
+# OR GitHub App intentionally disabled: zero-byte non-secret placeholder
+sudo install -o 10001 -g 10001 -m 0400 /dev/null /etc/cifi/github_app.pem
+
+# Verify ownership/permissions without reading or printing the key
+sudo stat -c '%u:%g %a %n' /etc/cifi/github_app.pem
+# Expected: 10001:10001 400 /etc/cifi/github_app.pem
+sudo namei -l /etc/cifi/github_app.pem
+```
+
+Recommended least privilege is host ownership `10001:10001` and mode `0400`
+(owner-read only; `0600` also works but is broader). The host directory
+`/etc/cifi` is `root:root` `0700`; the rootful Docker daemon can traverse it and
+the container only sees the bind-mounted file at `/run/secrets/github_app.pem`.
+After startup, verify metadata/readability only (`stat`/`os.access`), never
+`cat`/`print` the key. The zero-byte placeholder is safe only when
+`GITHUB_APP_ID` is unset, contains no key material, and does not validate a
+real GitHub App integration; when enabling the App, provide the real
+GitHub-generated PEM. Missing, unreadable, empty/whitespace or invalid PEM
+content fails startup validation closed.
+
+**Rootless Docker / user-namespace remapping (`userns-remap`):** container
+uid/gid `10001:10001` maps to a subordinate host uid/gid (commonly from
+`/etc/subuid`/`/etc/subgid`, starting range + `10001`; inspect daemon
+`userns-remap` config or namespace `uid_map`/`gid_map`). Own the host file by
+that mapped host uid:gid with mode `0400`, ensure directory traversal by the
+mapped identity, and validate with a temporary non-secret fixture before
+installing the real key. Do not blindly chown `10001:10001` or chmod
+world-readable. Docker Desktop's file-sharing layer does not preserve standard
+Linux uid/gid semantics and cannot prove host isolation; validate on the target
+Linux host.
+
+Static `docker compose config` validation and a non-secret Docker fixture probe
+were run locally (Docker Desktop/macOS) for the read-only mount behavior; they
+do not validate standard Linux host isolation, ARM64, or a real GitHub App.
+See [ARM64_STAGING_DEPLOYMENT.md]\(../production/ARM64_STAGING_DEPLOYMENT.md)
+section 7 for the full procedure and zero-byte placeholder guidance.
+
 ## First deployment

 ```bash
@@ -153,17 +219,19 @@ migration environment and enabling PostgreSQL audit triggers are **Planned**.
 ## TLS, reverse proxy and ingress

 TLS terminates at an external reverse proxy / load balancer / managed ingress in
-front of the Compose host. The frontend container only serves plain HTTP on
-`127.0.0.1:8080` for that proxy to reach. A minimal nginx TLS terminator
-reference (not provisioned or TLS-tested here) is:
+front of the Compose host. For the approved Oracle/DuckDNS staging target that
+proxy is **host-installed Caddy** with automatic Let's Encrypt certificates.
+The frontend container only serves plain HTTP on `127.0.0.1:8080` for that proxy
+to reach. A minimal nginx TLS terminator reference (not provisioned or
+TLS-tested here) is:

 ```nginx
 server {
     listen 443 ssl http2;
-    server_name app.example.com;
+    server_name <staging-subdomain>.duckdns.org;

-    ssl_certificate     /etc/letsencrypt/live/app.example.com/fullchain.pem;
-    ssl_certificate_key /etc/letsencrypt/live/app.example.com/privkey.pem;
+    ssl_certificate     /etc/letsencrypt/live/<staging-subdomain>.duckdns.org/fullchain.pem;
+    ssl_certificate_key /etc/letsencrypt/live/<staging-subdomain>.duckdns.org/privkey.pem;

     add_header Strict-Transport-Security "max-age=63072000; includeSubDomains" always;

@@ -181,32 +249,58 @@ server {
 }
 server {
     listen 80;
-    server_name app.example.com;
+    server_name <staging-subdomain>.duckdns.org;
     return 301 https://$host$request_uri;
 }
 ```

+Approved Caddy/DuckDNS staging design (not provisioned or TLS-tested here) uses
+a host-installed Caddy systemd service listening on public `80/443` and
+proxying to `127.0.0.1:8080`. Caddy obtains/renews the certificate for the
+owner's free DuckDNS hostname `https://<staging-subdomain>.duckdns.org`,
+redirects HTTP to HTTPS, sets HSTS, and denies `/metrics`:
+
+```caddyfile
+{$CIFI_HOSTNAME} {
+    header Strict-Transport-Security "max-age=63072000; includeSubDomains"
+
+    @metrics path /metrics /metrics/*
+    respond @metrics 404
+
+    reverse_proxy 127.0.0.1:8080
+
+    log {
+        output stdout
+        format json
+    }
+}
+```
+
+See [ARM64_STAGING_DEPLOYMENT.md]\(../production/ARM64_STAGING_DEPLOYMENT.md)
+for the full Caddy/DuckDNS plan, placeholders and verification steps.
+
 Checklist:

-1. Redirect HTTP to HTTPS; only expose 443 publicly. The session cookie is
-   `Secure` in production.
-2. Send `X-Forwarded-Proto https`. Set `RATE_LIMIT_TRUSTED_PROXY_HOPS` to the
-   exact number of proxies you control that append to `X-Forwarded-For` (Compose
-   sets `1` for the bundled nginx; add one if the external TLS proxy also
-   appends). With the wrong value, rate limits key on the proxy address or
-   ignore the header.
-3. Keep `/metrics` blocked at the public ingress. `frontend/nginx.conf` also
-   returns `404` for `/metrics`. Scrape `api:8000/metrics` from inside the
-   Docker network or a private monitoring network.
+1. Redirect HTTP to HTTPS; only expose ports 80 and 443 publicly (80 for
+   Let's Encrypt HTTP-01/redirect). The session cookie is `Secure` in
+   production.
+2. Send `X-Forwarded-Proto https`. `RATE_LIMIT_TRUSTED_PROXY_HOPS=2` in
+   production Compose matches the approved `Internet → Caddy → nginx →
+   FastAPI` chain because Caddy and frontend nginx both append to
+   `X-Forwarded-For`. If the ingress chain changes, update this to the exact
+   number of trusted proxies (never trust arbitrary client-supplied headers).
+3. Keep `/metrics` blocked at the public ingress (Caddy denies it) and at
+   `frontend/nginx.conf` (returns `404`). Scrape `api:8000/metrics` from inside
+   the Docker network or a private monitoring network.
 4. Allow only `/api/v1`, `/health`, `/health/ready` and static SPA routes through
    the frontend. `/docs`, `/redoc` and `/openapi.json` are disabled by default
    in production.
 5. Do not expose PostgreSQL (`5432`) or Redis (`6379`) on any host port. The
    production Compose file does not; keep it that way if you add a proxy or
    sidecar.
-6. Configure HSTS at the TLS terminator (nginx in the container intentionally
-   does not, because plain HTTP between the TLS proxy and nginx would make HSTS
-   misleading).
+6. Configure HSTS at the TLS terminator/Caddy (nginx in the container
+   intentionally does not, because plain HTTP between the TLS proxy and nginx
+   would make HSTS misleading). API responses also send HSTS in production.

 CSP on the browser-facing frontend origin (set in `frontend/nginx.conf`):
 `default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors
@@ -271,8 +365,10 @@ Implemented and verified:
   `frontend`, `postgres` and `redis`: read-only root filesystems, `/tmp` tmpfs
   (plus PostgreSQL socket and nginx cache tmpfs where needed), `cap_drop: ALL`
   with only minimum `cap_add` capabilities for the stateful images,
-  `no-new-privileges:true`, no privileged mode, no Docker socket, no host bind
-  mounts.
+  `no-new-privileges:true`, no privileged mode, no Docker socket, no arbitrary
+  host bind mounts (the read-only GitHub App PEM Compose secret is the only
+  host file mount; Compose ignores its `uid`/`gid`/`mode`, so host ownership
+  `10001:10001` and mode `0400` apply on standard Linux rootful Docker).
 - Internal-only PostgreSQL/Redis (no published ports); frontend port bound to
   `127.0.0.1` by default; dedicated `edge`/`backend` bridge networks.
 - Least-privilege runtime DB role; migration owner role isolated to one-shot
@@ -283,7 +379,7 @@ Implemented and verified:
   `Cross-Origin-Opener-Policy`, `server_tokens off`, `/metrics` denied.
 - Production defaults: JSON logs, `Secure` session cookies, docs disabled,
   metrics disabled with required bearer token if enabled, rate limiting
-  required, trusted proxy hops set for the bundled reverse proxy.
+  required, trusted proxy hops set to `2` for the Caddy + bundled nginx chain.

 **Planned / not done in Phase 17 (tracked, not claimed as implemented):**

@@ -304,10 +400,14 @@ Implemented and verified:
   (Phase 23 post-audit hardening). They still use the image default users and
   password authentication without TLS/ACLs; datastore TLS/ACLs remain
   **Planned**.
-- Secret delivery is a host `0600` env file; Docker secrets / orchestrator
-  secret manager integration is **Planned**. TLS between API/worker and
-  PostgreSQL is **Planned** (Compose network is private, but traffic is not
-  TLS-encrypted).
+- Secret delivery is a host `0600` env file plus a read-only file-backed
+  Compose secret for the GitHub App PEM (`GITHUB_APP_PRIVATE_KEY_FILE` →
+  `/run/secrets/github_app.pem`); Compose ignores `uid`/`gid`/`mode` for
+  file-backed secrets, so host ownership `10001:10001` and mode `0400` (or
+  mapped host uid/gid for rootless/userns-remap) are required. A dedicated
+  secret manager / orchestrator secret store is **Planned**. TLS
+  between API/worker and PostgreSQL is **Planned** (Compose network is private,
+  but traffic is not TLS-encrypted).
 - Backups are manual commands in the runbook; encrypted offsite backup
   automation and restore drills are **Planned**.
 - Centralized log shipping/retention, worker HTTP metrics endpoint, tracing and
@@ -326,6 +426,11 @@ Implemented and verified:

 ## Verification record (2026-12-26)

+> Historical record: this local Compose smoke predates the Phase 23
+> Caddy/DuckDNS, PEM-secret-mount and R2 configuration changes and was not
+> re-run in that round (Docker daemon unavailable). The production Compose
+> smoke used a temporary fake env file.
+
 Run from the repository root with a temporary production-style env file (fake
 credentials, never committed):

diff --git a/docs/deployment/RUNBOOK.md b/docs/deployment/RUNBOOK.md
index 777deb2..6442aea 100644
--- a/docs/deployment/RUNBOOK.md
+++ b/docs/deployment/RUNBOOK.md
@@ -10,13 +10,41 @@ export CIFI_COMPOSE="docker compose --env-file $CIFI_ENV -f docker-compose.prod.
 ```

 Never paste real secrets into shell history, tickets or logs. Prefer a secret
-manager on the host; files should be mode `600`.
+manager on the host; files should be mode `600`. The GitHub App PEM is a
+separate host-only file (default `/etc/cifi/github_app.pem`) mounted read-only
+through the `github_app_private_key` file-backed Compose secret at
+`/run/secrets/github_app.pem`; it must stay outside the repository and image.
+The backend services `migrate`, `api`, `worker` and `beat` run as uid/gid
+`10001:10001` (from `backend/Dockerfile` `USER 10001:10001`; no Compose `user:`
+override). Compose file-backed secrets are bind mounts and Compose ignores
+`uid`, `gid` and `mode` for them, so host ownership/mode are authoritative.
+On standard Linux rootful Docker without `userns-remap`, create `/etc/cifi`
+(`root:root`, `0700`) and install the PEM owned by `10001:10001` with mode
+`0400` (owner-read only; never world-readable). Under rootless Docker or
+`userns-remap`, use the mapped host uid/gid (commonly subuid/subgid start +
+`10001`; verify from daemon/namespace mapping) with mode `0400` and validate
+with a temporary non-secret fixture before installing the real key.
+
+Compose requires the host source file to exist at `up`; if the GitHub App is
+intentionally disabled (`GITHUB_APP_ID` unset), a zero-byte empty non-secret
+placeholder file owned by `10001:10001` with mode `0400` (mapped host uid/gid
+for rootless/userns-remap) at that path is safe: the app does not read/parse it
+when the App is disabled, and the placeholder does not validate a real GitHub
+App integration. When enabled, use the real GitHub-generated PEM; missing,
+unreadable, empty/whitespace or invalid PEM content fails startup validation
+closed. Verify metadata only with
+`sudo stat -c '%u:%g %a %n' /etc/cifi/github_app.pem` (expected
+`10001:10001 400`); never print the key. The approved staging ingress is
+host-installed Caddy with Let's Encrypt for a free DuckDNS hostname, proxying
+to loopback `127.0.0.1:8080`; `RATE_LIMIT_TRUSTED_PROXY_HOPS=2` matches the
+`Internet → Caddy → nginx → FastAPI` chain.

 ## 1. Deploy / update

 ```bash
 # Review pending changes and run tests/CI first (CI runs on every push/PR;
-# branch protection/required-check enforcement is still Planned).
+# owner reports main branch protection requires the six checks and blocks
+# force pushes/deletions as of 2026-12-27 — independent verification pending).
 git pull --ff-only

 # Take a database backup before schema changes (section 3).
@@ -41,7 +69,8 @@ lose data; restore from backup instead of running an untested downgrade.

 ## 2. Rollback

-1. Stop traffic at the TLS proxy or scale `frontend` to 0 if the API is broken.
+1. Stop traffic at the TLS proxy (for example stop/disable host Caddy or block
+   ingress) or scale `frontend` to 0 if the API is broken.
 2. Check out the previous known-good Git SHA (or pin image tags in a registry);
    rebuild/redeploy with `$CIFI_COMPOSE up -d --build`.
 3. If a migration is not backwards compatible, restore the pre-deploy backup
@@ -79,8 +108,10 @@ Notes:
 - Backups contain audit data and tenant/repository metadata: restrict access,
   encrypt at rest/in transit, and keep encrypted offsite copies (**Planned**
   automation).
-- Dump does not include raw log artifacts in the `log_data` volume or S3. Back
-  up the volume/bucket separately if point-in-time log recovery is required.
+- Dump does not include raw log artifacts in the `log_data` volume or the
+  private Cloudflare R2 bucket. Back up the volume/bucket separately if
+  point-in-time log recovery is required; R2 lifecycle/versioning is
+  owner-managed and not configured by the application.
 - `--no-owner` lets the restore run without the original owner roles; schema
   ownership remains with the restoring role (`cifi`), so re-run `db-init` after
   a restore to ensure runtime grants are present.
@@ -117,7 +148,8 @@ Redis is a broker and rate-limit store only; PostgreSQL is authoritative.
 | `APP_DB_PASSWORD` | Update `.env.production`, re-run `db-init` (it executes `ALTER ROLE`), then recreate `api`, `worker`, `beat`. |
 | `REDIS_PASSWORD` | Update `.env.production`, recreate `redis` (requires restart; broker messages are transient), then `api`, `worker`, `beat`. |
 | `SECRET_KEY` | **Rotating invalidates existing sessions, CSRF tokens, encrypted GitHub OAuth tokens and derived encryption keys.** Announce logout, update `.env.production`, recreate API/worker/beat; users must sign in again and re-link GitHub where required. |
-| `GITHUB_OAUTH_CLIENT_SECRET` / `GITHUB_APP_PRIVATE_KEY` / `GITHUB_WEBHOOK_SECRET` | Rotate in GitHub settings first, update `.env.production`, recreate `api`/`worker`. For webhook secret, keep the old secret only as long as GitHub delivery retries require. |
+| `GITHUB_OAUTH_CLIENT_SECRET` / `GITHUB_WEBHOOK_SECRET` | Rotate in GitHub settings first, update `.env.production`, recreate `api`/`worker`/`beat`. For webhook secret, keep the old secret only as long as GitHub delivery retries require. |
+| GitHub App private key | Rotate in GitHub App settings first, install the replacement host PEM at `/etc/cifi/github_app.pem` owned by `10001:10001` with mode `0400` on standard Linux rootful Docker (mapped host uid/gid under rootless/userns-remap; Compose ignores file-secret `uid`/`gid`/`mode`), then recreate `migrate`/`api`/`worker`/`beat` so Compose re-creates the read-only secret mount. Verify metadata only (`sudo stat -c '%u:%g %a %n' /etc/cifi/github_app.pem`); do not print the key or commit it. |
 | `METRICS_BEARER_TOKEN` | Generate a new token, update scraper config and `.env.production`, restart `api`. Keep `/metrics` private. |

 Restart only affected services (`$CIFI_COMPOSE up -d api worker beat`).
@@ -139,7 +171,7 @@ retention are **Planned**.
 Metrics (when `METRICS_ENABLED=true` and `METRICS_BEARER_TOKEN` is set):

 - Scrape `/metrics` directly from `api:8000` on the internal network; frontend
-  nginx returns `404` for `/metrics` and the public ingress must block it.
+  nginx returns `404` for `/metrics` and Caddy (the public ingress) denies it.
 - Useful series: `cifi_http_requests_total`, `cifi_http_request_duration_seconds`,
   `cifi_http_requests_in_flight`, `cifi_rate_limit_rejections_total`,
   `cifi_readiness_checks_total`, `cifi_webhook_events_total`,
@@ -153,6 +185,15 @@ Metrics (when `METRICS_ENABLED=true` and `METRICS_BEARER_TOKEN` is set):
   `api` and `worker`. It is writable only by uid `10001`. This works on a single
   host; for multiple hosts use `LOG_STORAGE_BACKEND=s3` or a shared volume with
   appropriate ownership.
+- The approved staging profile uses a private Cloudflare R2 bucket with
+  `LOG_STORAGE_BACKEND=s3`, `LOG_S3_REGION=auto`,
+  `LOG_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com`,
+  `LOG_S3_SERVER_SIDE_ENCRYPTION=false` (R2 encrypts at rest automatically and
+  does not implement the SSE-S3 request header),
+  `AWS_REQUEST_CHECKSUM_CALCULATION=when_required` and
+  `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required` (R2 does not support
+  full-object CRC-32 checksums). Live R2 save/read/delete/purge verification is
+  still required; see [S3_STORAGE_SETUP.md]\(../production/S3_STORAGE_SETUP.md).
 - Expired-log purge runs from Celery Beat (`LOG_PURGE_INTERVAL_MINUTES`) and
   removes stored artifacts whose expiry passed, bounded per batch. Monitor
   `cifi_logs_purged_total` and worker logs.
@@ -180,14 +221,19 @@ $CIFI_COMPOSE ps
 curl -sS -i http://127.0.0.1:8080/health
 curl -sS -i http://127.0.0.1:8080/health/ready
 curl -sS -i http://127.0.0.1:8080/api/v1/auth/me   # expect 401 envelope when signed out
-$CIFI_COMPOSE exec -T api id                       # expect uid=10001(cifi)
+$CIFI_COMPOSE exec -T api id                       # expect uid=10001(cifi) gid=10001(cifi)
 $CIFI_COMPOSE exec -T worker celery -A app.orchestration.celery_app:celery_app inspect ping
+$CIFI_COMPOSE exec -T api stat -c '%u:%g %a %n' /run/secrets/github_app.pem  # metadata only; expected 10001:10001 400
+$CIFI_COMPOSE exec -T api python -c "import os; print('pem_readable=', os.access('/run/secrets/github_app.pem', os.R_OK))"  # never print key contents
 ```

 If the API is unhealthy: inspect `api` logs; check `postgres`/`redis` health;
 verify `migrate`/`db-init` exited 0 (`$CIFI_COMPOSE ps -a`). If the frontend is
 unhealthy: check nginx logs and confirm CSP/headers with
-`curl -sSI http://127.0.0.1:8080/`.
+`curl -sSI http://127.0.0.1:8080/`. For the approved staging ingress, also check
+`systemctl status caddy`, `journalctl -u caddy --tail=100`, and public HTTPS
+health/headers at `https://<staging-subdomain>.duckdns.org/health/ready`
+(placeholder hostname; no live host exists in this repository environment).

 ## 11. Incident checklist

diff --git a/docs/security/SECURITY_ARCHITECTURE.md b/docs/security/SECURITY_ARCHITECTURE.md
index 815aa38..df70aba 100644
--- a/docs/security/SECURITY_ARCHITECTURE.md
+++ b/docs/security/SECURITY_ARCHITECTURE.md
@@ -883,9 +883,10 @@ Implementation assets and the full verified record are in
 - **TLS/ingress (external, not provisioned here):** documented reference
   topology expects a TLS proxy/load balancer in front of loopback `8080`, HTTP
   redirected to HTTPS, `X-Forwarded-Proto https`, `/metrics` blocked publicly,
-  and `RATE_LIMIT_TRUSTED_PROXY_HOPS=1` for the bundled nginx (increase only
-  for additional trusted proxies). Public deployment/TLS certificates and real
-  GitHub OAuth/App credentials were not available locally.
+  and `RATE_LIMIT_TRUSTED_PROXY_HOPS=2` for the approved `Internet → Caddy →
+  nginx → FastAPI` chain (bundled nginx alone would be `1`; change only for
+  trusted proxy changes). Public deployment/TLS certificates and real GitHub
+  OAuth/App credentials were not available locally.
 - **Database least privilege:** runtime `cifi_app` has DML only;
   `audit_logs` UPDATE/DELETE/TRUNCATE and `alembic_version` writes are revoked;
   `CREATE` on `public` is revoked. See section 4.
@@ -961,22 +962,30 @@ Implementation assets and the full verified record are in
   minor/patch updates (max 5 open PRs) for `uv` (`/backend`), `npm`
   (`/frontend`), `github-actions` (`/`), `docker` (`/backend`, `/frontend`)
   and `docker-compose` (`/`). No auto-merge.
-- **CodeQL and dependency review (CodeQL verified; dependency review blocked on
-  repository configuration):** `.github/workflows/codeql.yml` analyzes `python`
+- **CodeQL and dependency review (CodeQL verified; dependency review pending
+  post-enablement PR run):** `.github/workflows/codeql.yml` analyzes `python`
   and `javascript-typescript` with SHA-pinned CodeQL v4.39.7,
   `build-mode: none`, and a least-privilege `security-events: write` analysis
   job; the Security scans job runs pinned `actions/dependency-review-action`
   v5.0.1 on PRs (`fail-on-severity: high`). Static tests and actionlint pass;
   remote CodeQL runs `51989046835` on `99d9ad6` and `52059732806` on `ed028d5`
   succeeded for both languages. Dependency review was skipped on push as
-  intended, then ran and failed on recent Dependabot PR runs because the
-  repository's public dependency-graph page reports **Dependency graph is
-  disabled**; the owner must enable Dependency graph and rerun PR CI.
-- **Branch protection / repository settings (Planned):** required status
-  checks on `main`, Dependency graph, secret scanning/push protection and
-  Dependabot alert/security-update toggles require repository admin rights not
-  available locally; documented with an example API payload in
-  `docs/ci-cd/README.md`.
+  intended, then failed on 2026-12-26 Dependabot PR runs while the repository's
+  public dependency-graph page reported **Dependency graph is disabled**
+  (historical). The owner reports Dependency graph enabled on 2026-12-27;
+  public `/dependency-graph/sbom` now returns `200` SPDX JSON and
+  dependency-graph update runs succeeded (independent corroboration). No
+  post-enablement PR CI run has been observed yet, so rerun PR CI and verify
+  dependency review passes.
+- **Branch protection / repository settings (owner-reported configured
+  2026-12-27; not independently verified):** the owner reports required status
+  checks on `main` (the six checks), Dependency graph, Dependabot
+  alerts/security updates, secret scanning/push protection (where available)
+  and force-push/deletion blocking are configured. Dependency graph is
+  independently corroborated via public `/dependency-graph/sbom` `200` and
+  dependency-graph update runs; branch protection/required checks and the other
+  toggles require repository-admin access not available locally (public API
+  `401`). Documented with an example API payload in `docs/ci-cd/README.md`.
 - **Continuous deployment (Planned):** no registry push, image signing,
   digest promotion or automated deploy workflow exists; deployment remains
   the manual Compose procedure in `docs/deployment/README.md`.
@@ -986,7 +995,7 @@ permissions, no `pull_request_target`, SHA-pinned Actions, `checkout`
 credential persistence disabled, required jobs/triggers, pinned scanner
 digests and pinned service images, fail-closed scan flags, dependency-review
 PR gating, CodeQL least-privilege workflow, gitleaks allowlist narrowness,
-Dependabot coverage and documented **Planned** branch protection/CD).
+Dependabot coverage and documented branch-protection status/**Planned** CD).

 **Verified (2026-12-26, including Phase 19 re-run):** local actionlint/
 Gitleaks (20 commits, no leaks)/Semgrep (0 findings)/Bandit/pip-audit/npm
@@ -996,7 +1005,8 @@ audit/Trivy/SBOM and Compose smoke; remote GitHub Actions run `51959969503` on
 duplicated fake fixture literal in `test_ci_config.py` (removed and narrowly
 allowlisted historically in the follow-up). Dependabot opened 13 update PRs
 (none auto-merged); branch protection was not readable without authentication
-and remains **Planned**.
+at that snapshot, and the owner reported it configured on 2026-12-27
+(independent verification pending).

 ## 3. Transport and HTTP hardening (implemented)

@@ -1053,11 +1063,11 @@ and remains **Planned**.
 |---|---|---|
 | Audit/evidence retention | Automatic audit-log retention/purge; owner/migration role still owns `audit_logs` (runtime-role append-only grants are implemented in Phase 17); optional separate evidence TTL | Post-15 / 17+ |
 | Log/metrics retention | Centralized log shipping/retention, worker HTTP metrics endpoint, distributed tracing/error-tracking SDK; frontend nginx blocks `/metrics` and production Compose publishes only frontend loopback port — external TLS proxy/WAF and network policy still needed | 17+ |
-| Abuse quotas | Per-tenant task quotas and edge/WAF DDoS protection; `RATE_LIMIT_TRUSTED_PROXY_HOPS` must match the deployed proxy chain (Compose sets `1` for bundled nginx) | Post-15 / 17+ |
+| Abuse quotas | Per-tenant task quotas and edge/WAF DDoS protection; `RATE_LIMIT_TRUSTED_PROXY_HOPS` must match the deployed proxy chain (production Compose sets `2` for Caddy + bundled nginx) | Post-15 / 17+ |
 | Frontend hosting | **Implemented Phase 17:** unprivileged nginx static SPA with restrictive CSP/security headers and `/metrics` 404; external TLS terminator not provisioned here | 17 |
 | Investigation | Deterministic engine authoritative; LLM adapter has no tools and only sees redacted evidence | 10 |
 | Containers | **Implemented Phases 17/18 + Phase 23 post-audit:** app containers non-root, read-only rootfs, `cap_drop: ALL`, `no-new-privileges`, internal databases, least-privilege runtime DB role, CI Trivy HIGH/CRITICAL scans + CycloneDX SBOM artifacts; PostgreSQL/Redis read-only/tmpfs/cap-drop hardening and digest pinning of Dockerfile/Compose/CI images. **Planned:** image signing/registry publishing, TLS/ACLs to datastores, secret manager, encrypted offsite backups | 17 / 18 / 23 |
-| CI/CD | **Implemented Phase 18 + Phase 23 post-audit:** Gitleaks, Semgrep, Bandit, pip-audit, npm audit, Trivy image scans/SBOM, Dependabot, SHA-pinned Actions/digest scanner images, digest-pinned base/service images, least-privilege workflow, CodeQL workflow (remote runs successful for both languages) and PR dependency-review step (blocked because repository Dependency graph is disabled). **Planned:** branch protection/required checks, Dependency graph/security settings, secret scanning/push protection, image signing/registry publishing, automated CD | 18 / 23 |
+| CI/CD | **Implemented Phase 18 + Phase 23 post-audit:** Gitleaks, Semgrep, Bandit, pip-audit, npm audit, Trivy image scans/SBOM, Dependabot, SHA-pinned Actions/digest scanner images, digest-pinned base/service images, least-privilege workflow, CodeQL workflow (remote runs successful for both languages) and PR dependency-review step (failed on 2026-12-26 while Dependency graph was disabled; owner reports Dependency graph enabled 2026-12-27, independently corroborated by public `/dependency-graph/sbom` `200`; post-enablement PR run pending). **Owner-reported configured (2026-12-27; not independently verified via unauth API):** branch protection/required checks, Dependency graph/security settings, secret scanning/push protection. **Planned:** image signing/registry publishing, automated CD | 18 / 23 |

 ## 6. Verification commands

diff --git a/docs/security/THREAT_MODEL.md b/docs/security/THREAT_MODEL.md
index 9d6917b..29c7ca1 100644
--- a/docs/security/THREAT_MODEL.md
+++ b/docs/security/THREAT_MODEL.md
@@ -95,11 +95,10 @@ GitHub ──HTTPS webhook (HMAC-SHA256)──> /api/v1/webhooks/github

 - Optional LLM explanation adapter (evidence-bounded, no tools, must not
   override deterministic analysis).
-- Image signing/attestation / digest pinning / registry publishing (CI
-  scanning and SBOMs are implemented in Phase 18); branch protection and
-  dependency-review/CodeQL SARIF uploads; TLS to PostgreSQL and Redis;
-  Docker/orchestrator secret delivery; hardening of the official
-  PostgreSQL/Redis containers; multi-host deployment.
+- Image signing/attestation and registry publishing (CI scanning, SBOMs,
+  CodeQL SARIF upload and base/service digest pinning are implemented); TLS to
+  PostgreSQL and Redis; secret-manager integration/automatic rotation;
+  multi-host deployment.
 - Automatic audit-log retention/purge and per-tenant task quotas (tracked
   post-Phase-15; audit rows are append-only in the app and have UPDATE/DELETE/
   TRUNCATE revoked for the runtime DB role; the owner role still owns them).
@@ -633,9 +632,10 @@ Planned / Accepted.
   counted) → `413`; webhook cap/signature rejection bounds unauthenticated
   work; Celery mode publishes investigation tasks after commit and
   queue/status endpoints are authenticated with RBAC and bounded queries.
-  Phase 17 Compose configures `RATE_LIMIT_TRUSTED_PROXY_HOPS=1` for the
-  bundled frontend nginx (which appends the observed client address), and
-  documents increasing it only when another trusted proxy is added.
+  Production Compose configures `RATE_LIMIT_TRUSTED_PROXY_HOPS=2` for the
+  approved `Internet → Caddy → nginx → FastAPI` chain (both host Caddy and the
+  bundled frontend nginx append the observed client address), and documents
+  changing it only when the trusted proxy chain changes.
   **Residual risk:** limits are per-IP, so clients behind one NAT share a
   budget; in-process fallback is per worker process; there is no edge/WAF DDoS
   protection yet; API/webhook ingestion still executes bounded synchronous DB
@@ -704,11 +704,18 @@ Planned / Accepted.
   `cryptography` was upgraded to 50.0.2; `pip-audit`, `npm audit`, Bandit and
   Semgrep report clean; Gitleaks full-history scan reports no leaks after a
   narrow test-fixture allowlist; Trivy reports 0 fixable HIGH/CRITICAL
-  findings on both built images; Dependabot is configured. **Gaps:** branch
-  protection/required checks, dependency-review action, CodeQL/secret scanning
-  and push protection are **Planned** (require repository settings/admin);
-  base/service images are not digest-pinned; no image signing/attestation or
-  registry publishing. Remote CI was observed: the first push run caught a
+  findings on both built images; Dependabot is configured; base/service images
+  are digest-pinned; CodeQL workflow and PR dependency-review step are
+  implemented. **Repository settings:** the owner reports (2026-12-27)
+  Dependency graph, Dependabot alerts/security updates, secret
+  scanning/push protection (where available) and `main` branch protection with
+  the six required checks plus force-push/deletion blocking enabled.
+  Dependency graph is independently corroborated via public
+  `/dependency-graph/sbom` `200`; branch protection/required checks and the
+  other toggles remain owner-reported only (unauthenticated API `401`), and a
+  post-enablement PR dependency-review run is pending. **Gaps:** no image
+  signing/attestation or registry publishing; datastore TLS/ACLs, secret
+  manager/rotation and multi-host hardening remain planned. Remote CI was observed: the first push run caught a
   duplicated fake fixture literal in the new CI-config test (Gitleaks job
   failed; fixed in follow-up `d35d5e9`), the follow-up run completed with all
   six jobs successful, and the Phase 19 validation push (`5436c56`, run
@@ -883,7 +890,7 @@ Planned / Accepted.
 | T11 | Token exposed to browser | High | **Implemented** | 4 |
 | T13 | Unbounded log processing | High | **Implemented** bounds (ingestion/parser/comparison/evidence/worker limits/retry/purge) | 6/7/8/9/10/11 |
 | T14 | Archive bomb / zip slip | High | Mitigated by design (no archives) | 6 |
-| T17 | Supply-chain compromise | High | **Implemented — Phase 18** with residual gaps (CI scans, Dependabot, SHA-pinned Actions; branch protection/signing/digest pinning planned) | 2/10/18 |
+| T17 | Supply-chain compromise | High | **Implemented — Phase 18** with residual gaps (CI scans, Dependabot, SHA-pinned Actions/digest pinning; branch protection owner-reported configured 2026-12-27; image signing/registry publishing planned) | 2/10/18 |
 | T19 | Prompt injection | High | Partial (deterministic parser/classifier/comparison/hypotheses; no LLM yet) | 10 |
 | T04 | Webhook replay | Medium | **Implemented** | 5 |
 | T05 | Mass assignment | Medium | **Implemented** | 3 |

## Appendix B. Full untracked-file inventory

Exact untracked file list (`git ls-files --others --exclude-standard`) and line
counts:

```
docs/production/ARM64_STAGING_DEPLOYMENT.md
docs/production/BACKUP_AND_DISASTER_RECOVERY.md
docs/production/CONTAINER_RELEASE_STRATEGY.md
docs/production/DEPENDABOT_REVIEW.md
docs/production/GITHUB_APP_SETUP.md
docs/production/LICENSE_DECISION.md
docs/production/OBSERVABILITY_READINESS.md
docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md
docs/production/PHASE_23_FINAL_PRECOMMIT_REVIEW.md
docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md
docs/production/S3_STORAGE_SETUP.md
docs/production/STAGING_DECISION.md
docs/production/STAGING_INTEGRATION_TEST_PLAN.md
docs/production/STAGING_SECRETS_CHECKLIST.md

Line counts:
docs/docs/production/ARM64_STAGING_DEPLOYMENT.md (617 lines)
docs/docs/production/BACKUP_AND_DISASTER_RECOVERY.md (188 lines)
docs/docs/production/CONTAINER_RELEASE_STRATEGY.md (161 lines)
docs/docs/production/DEPENDABOT_REVIEW.md (158 lines)
docs/docs/production/GITHUB_APP_SETUP.md (369 lines)
docs/docs/production/LICENSE_DECISION.md (121 lines)
docs/docs/production/OBSERVABILITY_READINESS.md (120 lines)
docs/docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md (328 lines)
docs/docs/production/PHASE_23_FINAL_PRECOMMIT_REVIEW.md (2201 lines)
docs/docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md (509 lines)
docs/docs/production/S3_STORAGE_SETUP.md (253 lines)
docs/docs/production/STAGING_DECISION.md (304 lines)
docs/docs/production/STAGING_INTEGRATION_TEST_PLAN.md (221 lines)
docs/docs/production/STAGING_SECRETS_CHECKLIST.md (309 lines)
```

## Appendix C. Diff statistics, `git status --short`, and `git diff --check`

`git diff --stat`:

```
 .env.example                                 |  49 +++++++-
 PRODUCTION_READINESS_MATRIX.md               | 136 ++++++++++++++------
 backend/app/api/deps.py                      |   5 +-
 backend/app/core/config.py                   |  46 +++++--
 backend/tests/unit/test_ci_config.py         |   2 +-
 backend/tests/unit/test_config.py            | 141 ++++++++++++++++++++-
 backend/tests/unit/test_deployment_config.py | 162 +++++++++++++++++++++++-
 backend/tests/unit/test_rate_limit.py        |  24 ++++
 docker-compose.prod.yml                      |  55 ++++++++-
 docs/architecture/overview.md                |   8 +-
 docs/ci-cd/README.md                         |  48 +++++---
 docs/deployment/README.md                    | 177 +++++++++++++++++++++------
 docs/deployment/RUNBOOK.md                   |  64 ++++++++--
 docs/security/SECURITY_ARCHITECTURE.md       |  44 ++++---
 docs/security/THREAT_MODEL.md                |  35 +++---
 15 files changed, 844 insertions(+), 152 deletions(-)
```

`git status --short`:

```
 M .env.example
 M PRODUCTION_READINESS_MATRIX.md
 M backend/app/api/deps.py
 M backend/app/core/config.py
 M backend/tests/unit/test_ci_config.py
 M backend/tests/unit/test_config.py
 M backend/tests/unit/test_deployment_config.py
 M backend/tests/unit/test_rate_limit.py
 M docker-compose.prod.yml
 M docs/architecture/overview.md
 M docs/ci-cd/README.md
 M docs/deployment/README.md
 M docs/deployment/RUNBOOK.md
 M docs/security/SECURITY_ARCHITECTURE.md
 M docs/security/THREAT_MODEL.md
?? docs/production/ARM64_STAGING_DEPLOYMENT.md
?? docs/production/BACKUP_AND_DISASTER_RECOVERY.md
?? docs/production/CONTAINER_RELEASE_STRATEGY.md
?? docs/production/DEPENDABOT_REVIEW.md
?? docs/production/GITHUB_APP_SETUP.md
?? docs/production/LICENSE_DECISION.md
?? docs/production/OBSERVABILITY_READINESS.md
?? docs/production/PHASE_23_CONFIGURATION_IMPLEMENTATION_REPORT.md
?? docs/production/PHASE_23_FINAL_PRECOMMIT_REVIEW.md
?? docs/production/PHASE_23_STAGING_AND_INTEGRATION_REPORT.md
?? docs/production/S3_STORAGE_SETUP.md
?? docs/production/STAGING_DECISION.md
?? docs/production/STAGING_INTEGRATION_TEST_PLAN.md
?? docs/production/STAGING_SECRETS_CHECKLIST.md
```

`git diff --check`:

```
(no output, exit 0 — clean)
```
