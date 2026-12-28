# Container Release Strategy

**Status:** Current build/scan/hardening baseline is **VERIFIED COMPLETE**;
registry publishing, signing/attestation, SBOM attestation and automated
CD/rollback are **ENGINEERING REQUIRED**; registry/provider/budget and approval
gates are **OWNER DECISION REQUIRED**.

No image was pushed to a registry, signed, attested or deployed publicly in
this round. Docker daemon was not available locally (`docker info` failed), so
no local image build/scan was rerun; remote CI evidence on HEAD `5ff53f7` is
recorded below.

Related: [docs/ci-cd/README.md](../ci-cd/README.md),
[docs/deployment/README.md](../deployment/README.md),
[docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md),
[STAGING_DECISION.md](STAGING_DECISION.md),
[BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md).

## 1. Current container and CI inventory (inspected)

| Component | Image / build | Runtime hardening | Current output / publication |
|---|---|---|---|
| Backend (`api`, `worker`, `beat`, `migrate`) | Multi-stage `backend/Dockerfile`: `ghcr.io/astral-sh/uv:0.13.9@sha256:...` builder, `python:3.13-slim-bookworm@sha256:...` builder/runtime; `uv sync --frozen --no-dev --extra s3 --no-install-project`; app/Alembic copied (no `.env`, tests/scripts excluded via `backend/.dockerignore`) | User `10001:10001`; pip and vendored pip removed; runtime has no package installer; `HOME=/tmp`; exposes 8000; uvicorn `--no-proxy-headers`; read-only rootfs/tmpfs/cap-drop/no-new-privileges set in prod Compose | Built locally by CI (`cifi-backend:ci`, `load: true`, `push: false`); no registry |
| Frontend | Multi-stage `frontend/Dockerfile`: `node:24-alpine@sha256:...` builder (`npm ci --no-audit --no-fund`, `npm run build`), `nginxinc/nginx-unprivileged:1.30.6-alpine@sha256:...` runtime; removes unused nginx modules, unpins nginx from APK world, runs `apk upgrade --no-cache`; `frontend/.dockerignore` excludes `.env*`, node_modules, dist | User `101`; listens 8080; read-only rootfs/tmpfs/cap-drop/no-new-privileges in prod Compose; nginx security headers/CSP, SPA fallback, `/api`/`/health` proxy, `/metrics -> 404`, body cap 1m | Built locally by CI (`cifi-frontend:ci`, `load: true`, `push: false`); no registry |
| Stateful services (Compose) | `postgres:16-alpine@sha256:...`, `redis:7-alpine@sha256:...` | Internal networks only, no host ports; read-only rootfs, tmpfs, cap_drop ALL + minimum cap_add, no-new-privileges; Postgres uses default user/auth without TLS; Redis password auth without ACL/TLS | Not built by application CI; pulled by Compose |
| CI build/scan | `.github/workflows/ci.yml` `containers` job: Buildx builds both images (no push), Trivy 0.77.0 generates CycloneDX SBOMs (`sbom-backend.cdx.json`, `sbom-frontend.cdx.json`) and fails on fixable HIGH/CRITICAL (`--ignore-unfixed --exit-code 1`); uploads `container-sboms` artifact retained 14 days | Actions pinned by full commit SHA; scanners digest-pinned; workflow token `contents: read`; no registry secrets | GitHub Actions artifact only; no registry, no cosign/attestation, no SLSA provenance, no long-term release artifact retention |
| Compose deployment | `docker-compose.prod.yml`: builds images from source on the target host (`build:` context for api/worker/beat/migrate/frontend); one-shot `migrate` + `db-init`; hardening anchors; only frontend loopback 127.0.0.1:8080 | Production env validation; no Docker socket/bind mounts (except documented volumes) | Manual `docker compose ... build/up`; no CD workflow |
| Version source | Backend `pyproject.toml` version `0.1.0`; frontend `package.json` version `0.1.0`, private; no git tags/releases observed (`git tag -l` empty); commit SHA is de facto build identity | — | No semantic release/versioning automation |

Observed CI evidence on HEAD `5ff53f7` (2026-12-27 via public GitHub API):
CI run `52060368526` completed `success` (all six jobs including **Container
build and scan**); CodeQL run `52060368511` completed `success` for both
languages. Historical local builds/Trivy scans and SBOM validation from Phase
18 are documented in `docs/deployment/README.md` and `docs/ci-cd/README.md`;
those were not rerun in this round.

## 2. Gaps to close for release-grade artifact delivery

1. **No immutable image publication/versioning.** CI builds `load: true` and
   discards the images; deployment host must build from source. There is no
   registry push, no `sha-<commit>`/semantic tag, no recorded image digest per
   commit, and no build-once/promote-many flow.
2. **No signing/attestation.** No cosign/Sigstore keyless signing, no SLSA
   provenance, no signed SBOM attestation, no admission/verification step on
   deploy. CycloneDX SBOM artifacts expire after 14 days and are not attached
   to a released image digest.
3. **No automated CD/approvals/rollback.** Deployment is manual Compose; no
   staging-first workflow, GitHub Environment approvals, OIDC short-lived
   registry/cloud auth, migration job gating or same-digest promotion.
4. **Rollback depends on source/Git + rebuild.** Current runbook says check out
   previous SHA and rebuild; without registry digests this is slower and less
   deterministic (base images are digest-pinned, helping reproducibility, but
   builds are not recorded as immutable digests). No automated rollback or
   previous-digest tracking.
5. **Source build on host may leave secrets/build context risk.** `.env*` is
   excluded from Docker contexts and `VITE_API_BASE_URL` is a non-secret build
   arg, but building on a production host requires source checkout + build
   tooling/cache; prebuilt verified images reduce host attack surface.
6. **Image hardening caveats to record:** Postgres/Redis run default image
   users/password auth without TLS/ACLs (tracked as datastore TLS/ACLs gap);
   frontend Dockerfile intentionally runs `apk upgrade --no-cache` at build
   time, so builds can pick up newer Alpine packages between base digest
   refreshes while remaining scanned by CI; backend runtime `.venv` is built
   with locked dependencies and includes optional boto3. Multi-arch images are
   not built/verified (CI runs default runner architecture; note if staging
   host is arm64 vs amd64, build there or add buildx platforms and validate).
7. **No registry/namespace/budget decision.** Owner must choose registry
   provider (GHCR, cloud registry, other), visibility, retention/cost and
   signing identity/keys.

## 3. Target release strategy (recommended; engineering required)

### 3.1 Build and artifact identity

- Build both images in CI on protected `main` (and tags/releases if adopted)
  after all six checks pass; push to the approved registry only from protected
  refs with least-privilege OIDC/short-lived credentials (no long-lived
  registry tokens in repo secrets if avoidable).
- Tag images with immutable identifiers:
  - `sha-<full-or-12-char-commit>` (required, unique per commit);
  - optional semantic `vX.Y.Z` / release tags pointing to the same digest;
  - never deploy mutable `latest` or bare `main`; record the exact OCI digest
    (`sha256:...`) in the release/deployment record.
- Add OCI labels (`org.opencontainers.image.source`,
  `org.opencontainers.image.revision`, `version`, `created`) and keep base
  image digests pinned. Avoid embedding secret values in build args/layers.
- Decide multi-arch support explicitly; build for the staging/production host
  architecture(s) and verify.

### 3.2 Supply-chain integrity and SBOM

- Keep Trivy scan gate on built images before push; fail on fixable
  HIGH/CRITICAL as today.
- Publish CycloneDX SBOM per image as an OCI attestation/referrer or attach to
  the release alongside the digest; retain for the release/retention policy
  (not only 14-day CI artifacts).
- Sign images and SBOM/provenance attestations (e.g. Sigstore cosign keyless
  OIDC with transparency log, or owner-approved key-based signing). Store
  verification policy in deployment runbook; deployment verifies signature +
  digest + SBOM/scan before running.
- Optionally add SLSA provenance/build attestation; record build workflow run
  and commit SHA.

### 3.3 Staging-first promotion and approvals

1. On approved change/merge to `main`, CI builds/scans/pushes immutable
   `sha-<commit>` images and signs/attests them.
2. CD workflow (protected environment `staging` with required reviewers)
   deploys the exact digest to staging, runs one-shot `migrate` + `db-init`,
   checks `/health/ready`, frontend/HTTPS smoke, and runs staging
   integration/smoke checks from
   [STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md).
3. Only after staging evidence and owner approval, promote **the same digest**
   to production (no rebuild). Require environment approval and branch/tag
   protection.
4. Deployment procedure keeps migrations additive/backwards-compatible first;
   destructive schema cleanup happens in a later release after old code/images
   are retired.
5. Rollback selects the previous known-good digest (recorded per deploy);
   rollback is image-only when schema is compatible, otherwise restore pre-deploy
   backup into a fresh DB per [BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md)
   and validate in scratch first. Do not run untested downgrades.

### 3.4 Near-term staging release procedure (owner-approved, interim)

Until registry/signing/CD exist, the approved staging option can deploy by:
checking out the reviewed commit SHA on the staging host, verifying `git status`
clean and commit matches the approved record, building images with Compose,
recording resulting local image IDs (`docker image inspect` fields) and
commit SHA, running Trivy/scan if available, and executing T0–T9 of
[STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md). This is
an interim staging path, not release-grade supply-chain delivery; record it as
such in the matrix.

## 4. Release checklist (to be used after owner decisions/implementation)

- [ ] Owner approves registry namespace/provider, signing method, retention
      and budget; staging/production targets and environment reviewers named.
- [ ] CI workflow extended to push only protected refs with OIDC/least
      privilege; images tagged `sha-<commit>`, signed, SBOM/provenance
      attached; base digests pinned and Dependabot review completed.
- [ ] Verification step (cosign verify / policy) documented and required
      before deployment.
- [ ] CD environment protection/approvals configured; secrets never printed;
      deployment uses exact digest.
- [ ] Staging deploy + full integration validation pass; evidence retained.
- [ ] Production promotion approval recorded; same digest deployed; post-deploy
      health/smoke and rollback test documented.
- [ ] Release notes/changelog updated; image/SBOM retained per policy; old
      digests retained for rollback window.
- [ ] No untrusted PR code receives registry/cloud write credentials
      (`pull_request_target` absent; no write permissions on PR jobs).

## 5. Explicit non-actions in this round

- No registry account/namespace, signing key/identity, CD workflow, hosted
  deployment or paid service created.
- No image built/pushed/signed; no commit/push; no workflow/config changed.
- No Dependabot PR merged; base image updates remain owner-reviewed PRs.
- Current manual Compose path and pinned base image digests remain as
  documented; no architecture change silently chosen.
