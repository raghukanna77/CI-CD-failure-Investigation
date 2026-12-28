# Dependabot Pull Request Review

**Status:** **OWNER DECISION REQUIRED** — 13 Dependabot pull requests are open
on `main`, none has been merged or auto-merged, and no PR branch was modified
or tested locally in this round (beyond read-only diff inspection).

Snapshot date: 2026-12-26 (PR metadata via public GitHub API; PR branches
fetched read-only for diff inspection). Repository HEAD: `5ff53f7` on `main`.

**Repository security settings follow-up (owner-reported, 2026-12-27):** the
owner reports Dependency graph, Dependabot alerts and security updates, secret
scanning and push protection (where available), and `main` branch protection
requiring the six CI checks with force pushes/deletions blocked are now
enabled. Dependency graph is independently corroborated: the public
`/dependency-graph/sbom` endpoint now returns `200` SPDX JSON (it returned
`404` on 2026-12-26), and dependency-graph update workflow runs `52064264748`
and `52065050045` completed `success` on `main`. Branch protection/required
checks and the remaining security toggles remain owner-reported only because
unauthenticated GitHub APIs cannot read them (`401`). No post-enablement PR CI
run has been observed yet, so dependency review passing on a Dependabot PR
remains to be verified. The earlier dependency-review failure is retained as
dated 2026-12-26 context below.

Related: [docs/ci-cd/README.md](../ci-cd/README.md),
[CONTAINER_RELEASE_STRATEGY.md](CONTAINER_RELEASE_STRATEGY.md),
[LICENSE_DECISION.md](LICENSE_DECISION.md),
[PRODUCTION_READINESS_MATRIX.md](../../PRODUCTION_READINESS_MATRIX.md).

## 1. Repository automation configuration (verified by inspection)

`.github/dependabot.yml` enables weekly checks (Monday 04:00 UTC, max 5 open
PRs per ecosystem/group) for:

- `uv` in `/backend` (grouped `backend-minor-patch` for minor/patch);
- `npm` in `/frontend` (grouped `frontend-minor-patch` for minor/patch);
- `github-actions` in `/`;
- `docker` in `/backend` and `/frontend` (Dockerfiles);
- `docker-compose` in `/` (both Compose files).

No auto-merge is configured. All PRs must go through CI, which runs six checks
(`Workflow lint`, `Backend checks`, `Frontend checks`, `Security scans`,
`Container build and scan`, `Playwright E2E`). On PRs, `Security scans`
includes `actions/dependency-review-action` v5.0.1 (`fail-on-severity: high`,
`show-patched-versions: true`), which failed on 2026-12-26 Dependabot PR runs
because Dependency graph was then disabled (historical; `/dependency-graph/sbom`
returned `404`). The owner reports Dependency graph enabled on 2026-12-27, and
public `/dependency-graph/sbom` now returns `200` SPDX JSON. No Dependabot PR
should be considered merge-ready until:

1. the owner's enablement of **Dependency graph** (reported 2026-12-27) is
   confirmed by a post-enablement PR CI run showing dependency review passes;
2. PR CI is rerun and all six checks pass (including dependency review);
3. the compatibility review below is completed for any major/cross-major
   upgrade; and
4. `main` branch protection (owner-reported configured 2026-12-27 with the six
   checks required; independent confirmation pending) is confirmed to require
   the six checks before merge.

Local review did **not** run `uv sync`/`npm ci`/tests on the PR branches, did
not merge, and did not change lockfiles. Check logs/statuses per PR were not
re-fetched individually in this review; the historical dependency-graph
blocker and current owner-reported status are documented in
`docs/ci-cd/README.md` and the matrix.

## 2. Open Dependabot PRs (13 total)

All PRs target `main`. "Files" are from observed diffs against `origin/main`.
Risk notes are engineering observations for the owner/reviewer; they are not
test results.

| PR | Title / ecosystem | Files / observed change | Upgrade type | Risk / compatibility notes | Recommendation |
|---|---|---|---|---|---|
| [#1](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/1) | bump `python` 3.13-slim-bookworm -> 3.15-slim-bookworm in `/backend` (docker) | `backend/Dockerfile` (builder + runtime base, digest-pinned) | Major runtime (3.13 -> 3.15) | Major language runtime jump; backend requires Python >=3.12; verify all wheel availability (psycopg binary, cryptography, pydantic-core, etc.), build/runtime image scan, full backend tests/migrations/Alembic, and Alpine/Debian package compatibility. Do not mix with unrelated upgrades. Production Compose still pins Postgres/Redis separately. Requires staging smoke if merged. | Defer until coordinated dependency/container upgrade; validate in dedicated branch + CI and staging before merge |
| [#2](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/2) | bump `node` 24-alpine -> 26-alpine in `/frontend` (docker) | `frontend/Dockerfile` builder base (digest-pinned) | Major runtime (24 -> 26) | Major Node jump; verify Vite 8/TypeScript/ESLint/Playwright/Vitest compatibility under Node 26; rebuild frontend image, `npm ci`, typecheck/lint/test/build, container scan and browser smoke. Not a production runtime dependency (static bundle), but build reproducibility matters. | Defer to grouped frontend tooling upgrade; validate CI/build/scan |
| [#3](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/3) | bump `nginxinc/nginx-unprivileged` 1.30.6-alpine -> 1.31.7-alpine in `/frontend` (docker) | `frontend/Dockerfile` runtime base (digest-pinned) | Minor container version (1.30 -> 1.31) | Verify unprivileged config compatibility (`pid /tmp/nginx.pid`, user uid 101, port 8080), Dockerfile `apk del` module list and `apk upgrade`, `nginx -t`, CSP/security headers/proxy routes, `/metrics -> 404`, image scan and E2E. Dependabot opened it individually because Docker updates are not grouped in config. | Candidate for early validation after dependency graph enabled; merge only with green CI + container/header smoke |
| [#4](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/4) | bump `postgres` 16-alpine -> 19-alpine in `docker-compose.yml` + `docker-compose.prod.yml` (docker-compose) | Both Compose files `postgres` and `db-init` images (digest-pinned) | Major datastore (16 -> 19) | Major PostgreSQL upgrade; **do not point an existing data volume at a new major version**. Validate init SQL/runtime role grants, migrations (`alembic upgrade head`/`check`), backup/restore into fresh volume, psycopg compatibility, healthcheck, hardened container flags (`cap_add`/tmpfs), and staging restore drill. Local developer volumes would need re-creation/upgrade tooling. | Defer; require dedicated migration/restore drill and staging validation; no merge without explicit owner approval |
| [#5](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/5) | bump `redis` 7-alpine -> 8-alpine in both Compose files (docker-compose) | Both Compose files `redis` image (digest-pinned) | Major broker (7 -> 8) | Major broker upgrade; validate Celery/redis-py compatibility (note separate backend client PR #13), `requirepass`/healthcheck, AOF volume compatibility, worker/beat connectivity, stale-job recovery, rate limiter behavior, hardened container flags. Broker is not source of truth, but recovery behavior should be staged. | Defer or coordinate with redis client #13; staging validation required |
| [#6](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/6) | bump `jsdom` 29.1.1 -> 31.3.0 in `/frontend` (npm dev) | `frontend/package.json`, `frontend/package-lock.json` (large lock churn) | Major dev/test environment (29 -> 31) | Dev dependency used by Vitest/jsdom tests; verify `npm ci`, typecheck/lint, Vitest suite, build and Playwright (does Playwright use jsdom? no, still full CI); lockfile dependency tree changes significantly (removes/updates many packages). Not shipped in production bundle. | Lower runtime risk; validate CI and merge when dependency graph/PR checks pass (or combine with frontend dev upgrade) |
| [#7](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/7) | bump `astral-sh/uv` 0.13.9 -> 0.14.0 in `/backend` (docker) | `backend/Dockerfile` builder base image (digest-pinned) | Minor build tool (0.13 -> 0.14) | Build-time tool only; verify `uv sync --frozen --no-dev --extra s3` behavior/CLI compatibility, locked install, image build/scan and backend tests. Also note CI workflow `UV_VERSION` remains `0.13.9` (separate `setup-uv` action pin); decide whether to keep aligned. | Low runtime risk; validate image build + CI; can align CI uv version separately |
| [#8](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/8) | bump `typescript` 6.0.3 -> 7.1.2 in `/frontend` (npm dev) | `frontend/package.json`, `frontend/package-lock.json` (major lock churn with platform-specific TS 7 packages) | Major dev/compiler (6 -> 7) | Current lock has `typescript-eslint` 8.77.0 peer range `typescript >=4.8.4 <6.1.0`; TypeScript 7 may conflict with eslint plugin/parser peer dependencies and `tsc` behavior. The PR diff shows major dependency tree churn. Validate `npm ci` (peer conflicts), `npm run typecheck`, `npm run lint`, `npm run build`, Vitest, Playwright. | Defer until `typescript-eslint` and frontend tooling explicitly support TS 7; do not merge blind |
| [#9](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/9) | bump backend-minor-patch group in `/backend` (uv) | `backend/pyproject.toml` (`sqlalchemy` spec `<2.1` -> `<2.2`), `backend/uv.lock`: sqlalchemy `2.0.59` -> `2.1.10`, boto3 `1.45.6` -> `1.45.7`, botocore `1.45.6` -> `1.45.8`; `greenlet` removed from lock | Minor group (SQLAlchemy 2.0 -> 2.1 is a significant minor; boto3/botocore patch) | Despite "minor/patch" grouping, SQLAlchemy 2.1 is a notable ORM minor with possible behavior/API changes and removal of `greenlet` dependency in the lock; verify full backend tests/mypy/Alembic check, SQLite? (project uses PostgreSQL), async/sync engine behavior, S3 tests, migrations, and container build. Boto3/botocore also pulls newer dependency metadata. | Validate carefully in dedicated branch with full backend/CI suite; if SQLAlchemy 2.1 shows risk, split/defer while allowing safe boto3 patch separately |
| [#10](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/10) | bump `pytest-cov` 6.3.0 -> 7.1.0 in `/backend` (uv dev) | `backend/pyproject.toml` (`pytest-cov <7` -> `<8`), `backend/uv.lock` | Major dev tool (6 -> 7) | Dev/test-only; CI currently does not run coverage reporting/threshold, so this does not affect production runtime. Verify dependency resolution (`uv sync --frozen`), pytest run, no plugin incompatibility; consider whether to enable coverage reporting as separate engineering work. | Low risk; candidate for early merge after all checks pass |
| [#11](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/11) | bump `cryptography` 50.0.2 -> 51.0.1 in `/backend` (uv) | `backend/pyproject.toml` (`cryptography>=50,<51` -> `>=50,<52`), `backend/uv.lock` | Major runtime crypto (50 -> 51) | Runtime dependency used for Fernet token encryption, PyJWT RS256, TLS/httpx crypto; major version bump can change OpenSSL/wheel behavior or deprecations. Verify full backend tests (crypto/security/OAuth/App JWT), pip-audit/bandit, image build/scan, runtime token encryption/JWT signing; stage login/install/sync flows. Also review PR #1 Python 3.15 wheel compatibility. | Candidate for early validation with full CI + staging crypto/auth smoke; merge only after all checks pass |
| [#12](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/12) | bump `mypy` 1.20.2 -> 2.5.0 in `/backend` (uv dev) | `backend/pyproject.toml` (`mypy <2` -> `<3`), `backend/uv.lock`: mypy 2.5.0 + new `ast-serialize` 0.13.1 | Major dev/type checker (1 -> 2) | Type-check-only; verify `uv sync --frozen`, `uv run mypy app` with possibly stricter/new diagnostics, `uv run pytest`, ruff, CI. Does not enter runtime image (`--no-dev`), but CI reliability matters. | Candidate after code fixes if new type errors appear; validate CI |
| [#13](https://github.com/raghukanna77/CI-CD-failure-Investigation/pull/13) | bump `redis` client 6.4.0 -> 8.2.1 in `/backend` (uv) | `backend/pyproject.toml` (`redis >=5,<7` -> `>=5,<9`), `backend/uv.lock` | Major client library (6 -> 8.2.1) | Runtime broker client used by Celery and async rate limiter; verify compatibility with Celery 5.4/5.7 and Redis server 7 (current) and 8 (PR #5), async Redis Lua script, connection errors/timeouts, rate-limit tests, orchestration tests, worker/Beat integration and staging recovery. Skip the intermediate 7.x major—review release notes for breaking changes. | Coordinate with Redis server decision; validate on staging with worker/rate-limit/recovery flows before merge |

## 3. Dependency-graph / CI blocker and repository settings

**2026-12-26 snapshot (historical):** the
`actions/dependency-review-action` step failed on Dependabot PR runs because
**Dependency graph was disabled** for the repository
(`/dependency-graph/sbom` returned `404`). That snapshot is retained for
context.

**2026-12-27 owner-reported status (independent evidence noted):**

- [x] **Dependency graph** enabled — owner-reported; independently corroborated
      by public `/dependency-graph/sbom` returning `200` SPDX JSON and
      dependency-graph update runs `52064264748` / `52065050045` completing
      `success`.
- [x] Dependabot alerts and Dependabot security updates enabled —
      owner-reported only (unauthenticated APIs cannot read the toggle).
- [x] Secret scanning and push protection enabled where available —
      owner-reported only (requires admin visibility to verify).
- [x] `main` protected requiring PR review and the six checks:
      `Workflow lint`, `Backend checks`, `Frontend checks`, `Security scans`,
      `Container build and scan`, `Playwright E2E`, with force pushes/deletion
      blocked — owner-reported only; public branch-protection API returns `401`.
- [ ] Rerun CI on a benign/Dependabot PR and confirm dependency review passes;
      verify a high/critical vulnerable change would fail (pending after
      enablement).
- [ ] View CodeQL alerts in repository security settings (CodeQL runs are
      green; alert visibility needs admin access if not public).

## 4. Suggested triage order (owner approval required; no merges done)

This ordering minimizes coupling and keeps hard-to-reverse upgrades separate:

1. **Repository configuration verification first:** the owner reports
   Dependency graph, security settings and branch protection enabled
   (2026-12-27; Dependency graph independently corroborated). Before merging
   any PR, confirm a post-enablement CI run shows dependency review passing and
   that required checks are enforced; do not assume the historical failure
   still applies or that the new settings block merge without evidence.
2. **Low-risk dev/tooling candidates after green CI:** #10 pytest-cov, #12
   mypy 2.5 (fix any new type errors), #6 jsdom 31, #7 uv 0.14
   (image build check). These are dev/build-only; still require all six CI
   checks.
3. **Runtime auth/storage patch/minor candidates with careful tests:** #11
   cryptography 51, #9 SQLAlchemy 2.1/boto3 group (consider splitting
   SQLAlchemy from patch updates if 2.1 risk is high; validate migrations and
   all backend tests), #13 redis client 8.2.1 (coordinate with #5).
4. **Frontend toolchain/runtime:** #3 nginx 1.31.7 (container build/header
   smoke), #8 TypeScript 7 only after typescript-eslint tooling compatibility
   is resolved, #2 Node 26 (build/test/scan).
5. **Major platform upgrades requiring coordinated staging/backup drills:**
   #1 Python 3.15 (build/runtime deps), #4 PostgreSQL 19 (fresh-volume
   migration/restore drill and backup), #5 Redis 8 (server + client
   compatibility/recovery). Do not combine these with unrelated code changes.

For every accepted PR: require all six CI checks green, source diff limited to
dependency/Dockerfile/lockfile files, no secrets introduced, lockfile
regenerated consistently (`uv.lock`/`package-lock.json`), and a decision record
of merge/defer. For major updates, add a staging smoke/recovery result after
merge or on a staging branch before production promotion. Rejected/deferred
PRs should be documented rather than silently closed if the owner wants an
audit trail.

## 5. Verification status

| Item | Status |
|---|---|
| Dependabot configuration (ecosystems, grouping, no auto-merge) | VERIFIED COMPLETE by file inspection |
| 13 open PR metadata and branch diffs | Inspected read-only (public API + local fetched remote branches); no merges, no local test runs on PR branches |
| PR dependency-review execution | IMPLEMENTED — LIVE VERIFICATION PENDING — 2026-12-26 failure was due to Dependency graph disabled; owner reports Dependency graph enabled 2026-12-27 and `/dependency-graph/sbom` returns `200`; post-enablement PR CI run not yet observed |
| Branch protection / required checks | Owner-reported configured 2026-12-27 with six required checks and force-push/deletion blocking; not independently verified (unauthenticated API `401`) |
| Repository security toggles (Dependabot alerts/security updates, secret scanning/push protection) | Owner-reported enabled 2026-12-27 (where available); not independently verified |
| Owner triage / merge decisions | OWNER DECISION REQUIRED — none made; all 13 remain open |
