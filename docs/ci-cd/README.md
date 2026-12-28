# CI/CD and repository automation (Phase 18)

This repository uses GitHub Actions for continuous integration, Trivy for
container/SBOM checks, CodeQL and dependency review for code/dependency
scanning, and Dependabot for dependency update pull requests.
Deployment remains the manual, production-style Compose procedure in
[docs/deployment/README.md](../deployment/README.md) until a deployment target
and credentials are provisioned; automated deployment (CD) and registry
publishing are **Planned** (not implemented).

## Workflow overview

[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) runs on:

- every push to `main`;
- every pull request targeting `main`;
- a weekly schedule (`17 3 * * 1`, Monday 03:17 UTC) so vulnerability scans
  re-evaluate a fresh advisory database even without a new commit;
- manual `workflow_dispatch`.

Concurrency is grouped by workflow and ref; pull-request runs cancel superseded
runs, while runs on `main` are not cancelled. The repository default token is
read-only (`permissions: contents: read`); no repository secrets are required
by CI.

| Required check name | Job | What it verifies |
|---|---|---|
| `Workflow lint` | `workflow-lint` | `actionlint` 1.7.12 parses/lints the GitHub Actions workflow (pinned Docker image by digest). |
| `Backend checks` | `backend` | With PostgreSQL 16 (`cifi_test`) and Redis 7 services: `uv sync --frozen --extra s3`; `ruff format --check` and `ruff check`; `mypy app`; `alembic upgrade head` and `alembic check`; OpenAPI export diff against `docs/api/openapi.json`; full `pytest` suite (including real PostgreSQL integration tests). |
| `Frontend checks` | `frontend` | Node 24 + `npm ci`; `npm run typecheck`, `npm run lint`, Vitest (`npm test`), production build (`npm run build`), and `npm audit --audit-level=high`. |
| `Security scans` | `security` | Gitleaks 8.30.1 over full git history with `.gitleaks.toml`; Semgrep (`p/python`, `p/secrets`, `p/typescript`) on `backend/app`, `backend/scripts`, `frontend/src`; Bandit 1.9.4 on `backend/app`; `pip-audit` 2.10.1 on the locked backend environment; PR-only dependency review failing on high/critical vulnerabilities (pinned `actions/dependency-review-action` v5.0.1). |
| `Container build and scan` | `containers` | BuildKit builds both production images (GHA cache, `load: true`, `push: false`), generates CycloneDX SBOMs with Trivy 0.77.0, and fails on fixable HIGH/CRITICAL image vulnerabilities (`--ignore-unfixed --exit-code 1`). SBOMs are uploaded as the `container-sboms` artifact for 14 days. |
| `Playwright E2E` | `e2e` | With PostgreSQL/Redis services, installs locked backend/frontend dependencies and Chromium, then runs `npm run test:e2e` against the isolated seeded `cifi_e2e` stack with a real Celery worker. Diagnostics are uploaded on failure. |

[`.github/workflows/codeql.yml`](../../.github/workflows/codeql.yml) runs
CodeQL analysis for `python` and `javascript-typescript` on pushes/PRs to
`main`, a weekly schedule (`27 4 * * 2`) and `workflow_dispatch`. It uses
`build-mode: none`, pins `github/codeql-action` by commit SHA, and limits the
`security-events: write` permission to the analysis job while the workflow
default remains `contents: read`.

Test-only credentials (`cifi_ci_test` for the ephemeral loopback PostgreSQL
service) are not production secrets; backend `SECRET_KEY` is generated per run
with `openssl rand -hex 32`; E2E generates a random per-run `SECRET_KEY` in
`frontend/e2e/run-e2e.mjs`. No live GitHub, OAuth, Docker registry, cloud or
LLM credentials are used.

### Supply-chain and security posture

- All third-party GitHub Actions references are pinned to full commit SHAs
  with version comments; Dependabot updates them.
- Scanner containers (Gitleaks, Semgrep, Trivy, actionlint) are pinned by
  digest. CI service images (`postgres:16-alpine`, `redis:7-alpine`) and all
  Dockerfile base images (`python:3.13-slim-bookworm`, `ghcr.io/astral-sh/uv`,
  `node:24-alpine`, `nginxinc/nginx-unprivileged:1.30.6-alpine`) are also
  pinned by tag plus `@sha256:` digest; Dependabot updates them through normal
  PRs and CI verifies builds/scans. Registry publishing/signing remains
  **Planned**.
- `actions/checkout` uses `persist-credentials: false` in every job; there is
  no `pull_request_target` trigger and no untrusted PR code receives a write
  token.
- Gitleaks runs over full history. `.gitleaks.toml` keeps the full default
  ruleset and allowlists only exact fake credential lines in
  `backend/tests/unit/test_redaction.py`, historical
  `frontend/e2e/run-e2e.mjs` (before the E2E secret became random), and one
  historical duplicated fixture line in `backend/tests/unit/test_ci_config.py`
  (the literal was removed in the follow-up commit; the first CI run caught it).
- Semgrep runs with metrics disabled and an explicit rule set on application
  code and scripts; tests are intentionally outside its target paths.
- Container scans fail the job on fixable HIGH/CRITICAL findings. SBOMs are
  CycloneDX JSON artifacts; no image is pushed to a registry and no image
  signing/attestation is performed (**Planned**).
- The Playwright failure artifact excludes `frontend/e2e/.tmp/fixtures.json`
  (test-only session tokens) and uploads only logs/Playwright reports;
  Playwright reports/traces can contain ephemeral seeded test-only cookies and
  expire after 7 days.

### Image hardening changes made with this phase

To make the container gate start clean:

- `backend/Dockerfile` removes `pip` and its bundled libraries from the final
  runtime image (the runtime only executes the pre-built `.venv`). The earlier
  Trivy HIGH findings were from pip's vendored `msgpack`, `setuptools` and
  `urllib3`.
- `frontend/Dockerfile` uses `nginxinc/nginx-unprivileged:1.30.6-alpine`, drops
  unused dynamic modules (`xslt`, `geoip`, `image-filter`, `njs`), unpins
  nginx in the APK world file and applies Alpine security upgrades at build
  time (nginx 1.30.9, current Alpine 3.24 packages), then runs as uid `101`.
  The image is scanned in CI on build.

## Dependency automation

[`.github/dependabot.yml`](../../.github/dependabot.yml) configures weekly
Dependabot checks (Monday 04:00 UTC, max 5 open PRs each) for:

- `uv` in `/backend` (`pyproject.toml` / `uv.lock`);
- `npm` in `/frontend`;
- `github-actions` in `/`;
- `docker` in `/backend` and `/frontend` (Dockerfiles);
- `docker-compose` in `/` (`docker-compose.yml` and `docker-compose.prod.yml`
  service images; Dependabot's `docker` ecosystem does not scan Compose files).

Minor/patch updates are grouped for `uv`, `npm` and `github-actions`; major
updates open individually. No auto-merge is configured, so every update goes
through the same CI checks.

**Repository settings (owner-reported 2026-12-27; not independently verified
unless noted):** the repository owner reports Dependency graph, Dependabot
alerts and Dependabot security updates, secret scanning and push protection
(where available), and `main` branch protection are enabled. Independent
public evidence corroborates Dependency graph: `/dependency-graph/sbom` now
returns `200` SPDX JSON and dependency-graph update runs `52064264748` /
`52065050045` completed `success` (the 2026-12-26 page/endpoint previously
reported disabled/`404`). Branch protection/required checks and the other
security toggles are owner-reported only because unauthenticated GitHub APIs
cannot read them (`401`). CodeQL analysis/upload
(`.github/workflows/codeql.yml`) ran successfully remotely for both languages
on `99d9ad6` (run `51989046835`) and on `ed028d5` (run `52059732806`). The PR
dependency-review action (Security scans job) is skipped on push as intended
and failed on 2026-12-26 Dependabot pull-request runs while Dependency graph
was disabled; no post-enablement PR CI run has been observed yet. Rerun PR CI
and verify that benign PRs pass and high/critical dependency changes are
blocked.

## Branch protection and required checks

**Owner-reported configured (2026-12-27; not independently verified from local
tooling):** the repository owner reports `main` branch protection is configured
with pull requests required, the six checks below required, and force pushes
and branch deletion blocked. Unauthenticated tooling cannot read branch
protection (`401 Requires authentication`), so independent confirmation using
repository-admin access remains pending. The expected configuration is:

- require a pull request before merging (approvals as appropriate for the team);
- require status checks to pass and mark these six checks as required:
  `Workflow lint`, `Backend checks`, `Frontend checks`, `Security scans`,
  `Container build and scan`, `Playwright E2E`;
- require branches to be up to date and conversation resolution;
- block force pushes and branch deletion;
- optionally include administrators.

Example reference (run by someone with admin rights; not run in this phase
because no admin token/`gh` is available locally):

```bash
gh api --method PUT repos/OWNER/REPO/branches/main/protection --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": [
      "Workflow lint",
      "Backend checks",
      "Frontend checks",
      "Security scans",
      "Container build and scan",
      "Playwright E2E"
    ]
  },
  "enforce_admins": false,
  "required_pull_request_reviews": {"required_approving_review_count": 1},
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
```

If check names change, update both the workflow `name:` values, this table and
the protection configuration together.

## Continuous deployment (Planned)

No automated deployment workflow exists yet because there is no target host,
registry, DNS/TLS certificate or deployment credential in scope. The manual
procedure in [docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md) remains the
deployment path. A future CD workflow should:

1. run only on protected tags/branches with GitHub Environment approvals;
2. authenticate to a registry/cloud with OIDC short-lived credentials rather
   than long-lived secrets;
3. push images, record immutable digests, generate/inspect SBOMs and sign
   attestations;
4. deploy to a staging target first, run migrations as a one-shot job, verify
   `/health/ready` and the frontend smoke check, then promote the same digest;
5. keep production secrets in a secret manager, never in workflow files or
   build logs.

## Local reproduction and verification

Run from the repository root unless noted. These are the same commands encoded
in the workflow:

```bash
# Workflow syntax/semantics (lints all workflow files)
docker run --rm -v "$PWD:/repo" -w /repo \
  rhysd/actionlint@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667 \
  .github/workflows

# Secret scan (full history; requires fetch-depth 0 in CI)
docker run --rm -v "$PWD:/repo" -w /repo \
  zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f \
  detect --source /repo --config /repo/.gitleaks.toml --redact --no-banner --exit-code 1

# Semgrep static analysis (from the repository root)
docker run --rm --entrypoint semgrep -v "$PWD:/src" -w /src \
  semgrep/semgrep@sha256:2408c330d17e5454690bb878ecbe48161ca20dca131c763128f0dc4b01e27d40 \
  scan --metrics=off --disable-version-check --error \
  --config p/python --config p/secrets --config p/typescript \
  backend/app backend/scripts frontend/src

# Python audits (from backend/ after uv sync --frozen --extra s3)
cd backend
uv run --with bandit==1.9.4 bandit -q -r app
uv run --with pip-audit==2.10.1 pip-audit
cd ..

# Frontend audit/build (from frontend/)
npm audit --audit-level=high

# Container SBOM + scan (images built locally as cifi-backend:ci / cifi-frontend:ci)
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
  aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36 \
  image --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 --no-progress cifi-backend:ci

# If the vulnerability DB download is slow, mount a cache volume and raise
# the timeout: add `-v cifi-trivy-cache:/root/.cache/trivy` before the image
# and `--timeout 15m` after `image`.
```

Backend tests in CI use a PostgreSQL/Redis service pair; locally the same
checks can be run against the Compose services with `TEST_DATABASE_URL` set to
`cifi_test` (see the root README test section). E2E runs with
`DATABASE_URL`/`E2E_DATABASE_URL` and `REDIS_URL` pointing at the services;
`backend/scripts/seed_e2e.py` creates and migrates `cifi_e2e`.

## Verification record (2026-12-26)

Local verification actually run for this phase:

- `actionlint` on `.github/workflows/ci.yml`: exit `0` (no findings).
- Gitleaks full-history scan: **no leaks found** (clean after narrow fixture
  allowlist; scanning the working tree separately also only flagged the local
  gitignored `.env`, confirming it is not allowlisted).
- Semgrep (`p/python`, `p/secrets`, `p/typescript`; 261 rules on 126 files):
  **0 findings** (after replacing dynamic `text()` SQL in `seed_e2e.py` with
  validated/trusted `exec_driver_sql`).
- Bandit 1.9.4 (`-q -r app`): clean; `pip-audit` 2.10.1: no known
  vulnerabilities; `npm audit --audit-level=high`: 0 vulnerabilities.
- Trivy 0.77.0 scans of built backend/frontend images after the Dockerfile
  fixes: **0 fixable HIGH/CRITICAL** findings; CycloneDX SBOMs generated
  successfully (backend: spec 1.7, 153 components; frontend: spec 1.7, 32
  components). The vulnerability DB download from `mirror.gcr.io` was slow
  locally, so the workflow passes `--timeout 15m` to Trivy; a local cache
  volume works too.
- Production-style Compose smoke re-run with the hardened images and a
  temporary fake env file (torn down with `down -v`): config/build/up OK,
  `/health/ready` 200 through nginx, CSP/security headers present, `/metrics`
  404 through nginx, frontend runs as uid `101` with nginx 1.30.9.
- Full backend/frontend/E2E test results are recorded in
  `DEVELOPMENT_PROGRESS.md` Phase 18.

### Remote GitHub Actions runs (observed 2026-12-26)

The first push of the workflow (`67f7860`, run
[51952583196](https://github.com/raghukanna77/CI-CD-failure-Investigation/actions/runs/51952583196))
completed with five of six jobs successful (`Workflow lint`, `Backend checks`,
`Frontend checks`, `Container build and scan`, `Playwright E2E`) and
`Security scans` failing in Gitleaks: the newly added
`backend/tests/unit/test_ci_config.py` duplicated one fake fixture literal
already used in the redaction tests. The literal was removed and the narrow
line-scoped historical allowlist was extended in follow-up commit `d35d5e9`.

The follow-up push run
[51952749110](https://github.com/raghukanna77/CI-CD-failure-Investigation/actions/runs/51952749110)
for `d35d5e9` completed with conclusion **success**; all six jobs succeeded:

| Job | Conclusion |
|---|---|
| `Workflow lint` | success |
| `Backend checks` | success |
| `Frontend checks` | success |
| `Security scans` | success |
| `Container build and scan` | success |
| `Playwright E2E` | success |

A later Phase 19 validation push (`5436c56`, run
[51959969503](https://github.com/raghukanna77/CI-CD-failure-Investigation/actions/runs/51959969503))
also completed with conclusion **success** and all six jobs successful.

Dependabot activated immediately after the config landed: its update workflow
is active and it opened 13 update PRs (major/cross-major updates individually
plus a grouped backend minor/patch PR); none were auto-merged. Unauthenticated
tooling cannot read branch protection (`401 Requires authentication`); the
owner reports branch protection/required-check enforcement configured on
`main` as of 2026-12-27 (independent verification pending), as documented
above.

### Post-audit hardening update (Phase 23, 2026-12-26)

- Pinned application/service base images and CI service containers to
  `@sha256:` digests; local backend/frontend image builds succeeded from the
  pinned digests.
- Added `.github/workflows/codeql.yml` (Python + JavaScript/TypeScript,
  SHA-pinned CodeQL v4.39.7, least-privilege `security-events: write` job) and
  a PR-only dependency-review step (`fail-on-severity: high`, pinned v5.0.1).
  Static workflow/config tests pass and actionlint passes for all workflows;
  remote CI run `51989046889` succeeded for all six jobs and CodeQL run
  `51989046835` succeeded for both languages on `99d9ad6` (later HEAD
  `ed028d5` passed CI `52059732849` and CodeQL `52059732806`); dependency
  review was skipped on push as intended but failed on 2026-12-26 Dependabot PR
  runs because **Dependency graph was then disabled** in repository settings.
  The owner reports dependency graph/security settings and branch protection
  enabled on 2026-12-27; public `/dependency-graph/sbom` now returns `200`
  (independent corroboration for dependency graph), while a post-enablement PR
  CI run and admin-level verification of branch protection/security toggles
  remain pending.
- Hardened production `postgres`/`redis` containers in
  `docker-compose.prod.yml` with read-only root filesystems, tmpfs mounts,
  `cap_drop: ALL` plus minimum `cap_add`, and `no-new-privileges`; a
  temporary-env health smoke passed and was removed with `down -v`.
