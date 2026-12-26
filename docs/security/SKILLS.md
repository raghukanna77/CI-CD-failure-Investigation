# Agent skills: verification and usage

- **Verified:** 2026-12-22
- **Installer:** `skills` v1.12.1 (`npx skills@latest`, vercel-labs/skills)
- **Install target:** `.agents/skills/` + `skills-lock.json`
- **Project state:** installed after review on 2026-12-22:
  `security-threat-model`, `ci-cd-security`, `security-audit`.
  `api-security-testing` (Strix) is **not** installed (it requires the Strix
  binary, Docker, an LLM provider key and explicit run approval; no LLM
  credential is available here). Install checks for the deferred/missing skills
  were performed in a temporary directory.

## 1. Verification results

| # | Requested source | Skill | Repository | `SKILL.md` | Install test | Snyk audit | Decision |
|---|---|---|---|---|---|---|---|
| 1 | `openai/skills` | `security-threat-model` | 200 | `skills/.curated/security-threat-model/SKILL.md` | Installed in temp | **FAIL / HIGH** (W007) | Install with constraints |
| 2 | `cloudflare/security-audit-skill` | `security-audit` | 200 | `skills/security-audit/SKILL.md` | Blocked by risk prompt | **FAIL / HIGH** (W007, W011, W013) | Install with constraints, or use as a manual checklist |
| 3 | `superagent-ai/skills` | `ci-cd-security` | 200 | `skills/ci-cd-security/SKILL.md` | Installed in temp | **Low risk** | Install |
| 4 | `usestrix/strix` | `api-security-testing` | 200 | `skills/api-security-testing/SKILL.md` | Blocked by risk prompt | **FAIL / HIGH** (W007, W011) | Do **not** install yet; requires Strix + Docker + LLM key and explicit authorization |
| 5 | `sentrymerlin/rust-tokio-axum-kit` | `docker-security-audit` | **404** | - | - | - | **Source does not exist** |
| 6 | `sable101/vitest-tdd-kit` | `fastapi-security-audit` | **404** | - | - | - | **Source does not exist** |

The installer command form in the brief (`--skill <name>`) is correct, but the
CLI refuses to auto-install skills rated High risk; it asks for confirmation.
That is a useful safety gate, not an error.

## 2. What each available skill actually does

### `security-threat-model` (OpenAI)

- Produces a repository-grounded STRIDE threat model, enumerating trust
  boundaries, assets, attacker capabilities, abuse paths and mitigations.
- Output contract lives in `references/prompt-template.md`.
- Contains **no executable code** (Markdown + one YAML agent descriptor).
- Snyk W007: its discovery step tells the model to search for secrets/config
  handling, which can pull credential values into context.

**Constraint:** never point repository discovery at `.env`, `*.pem`, key
material or `~/.ssh`. Scan `backend/app`, `backend/tests`, `docs`,
`docker-compose.yml`, `.env.example`. Redact any value encountered.

### `security-audit` (Cloudflare)

- Large (≈40 KB) multi-workflow audit: diff review, unit review, lifecycle,
  dependency checks, entry-point authorization review.
- Includes `advise.cjs` and per-workflow Markdown. The diff workflow reads PR
  diffs (`build-packet.cjs`).
- Snyk: W007 (credential handling), W011 (third-party diff content can carry
  prompt injection), W013 (system-service modification guidance).

**Constraint:** run diff/unit reviews only on branches authored in this repo or
on content you have read. Do not let it read `.env`. Treat PR text as
untrusted. Do not run its dependency step without approval (network access).

### `ci-cd-security` (Superagent)

- Pure GitHub Actions YAML scanner. No shell execution, no network.
- Checks dangerous triggers, `pull_request_target`, action pinning, token
  permissions, cache poisoning, template injection, secret exfiltration.
- Low risk; installed cleanly in the temp test.

**Constraint:** none beyond normal review. The Phase 18 workflow
(`.github/workflows/ci.yml`) follows its checks (SHA-pinned Actions,
least-privilege `permissions: contents: read`, no `pull_request_target`,
`persist-credentials: false`); re-run the skill when the workflow changes.

### `api-security-testing` (Strix)

- Drives **Strix**, an autonomous pentest agent, against an API using an
  OpenAPI schema and multiple credential sets. It actively exploits BOLA/IDOR,
  auth flaws, SSRF, injection and resource-consumption issues.
- Requires the `strix` binary, Docker, and an LLM provider key.
- Snyk W007: instructs passing live tenant/admin tokens inline on the command
  line; W011: reads third-party response content.

**Constraint:** never run against a shared, production or third-party target.
Only against a locally running instance with disposable test data, with
explicit approval per run. Credentials must come from environment variables,
not prompt text. **Not installed now** because there is no authenticated API to
test and it would add an LLM/Docker dependency to the toolchain.

## 3. Missing skills and substitutes

The two 404 repositories are not replaced with look-alike repositories found by
name alone — that is how supply-chain attacks get in. Instead:

| Missing capability | Substitute |
|---|---|
| Docker security audit | Phases 17-19: non-root multi-stage Dockerfiles, `cap_drop: ALL`, read-only rootfs, internal datastores, Trivy scans + SBOM, `docker inspect`/role/backup/browser smoke probes (see `docs/deployment/README.md` and `DEVELOPMENT_PROGRESS.md`). Review against CIS Docker Benchmark. |
| FastAPI security audit | `security-audit` (Cloudflare) + `security-threat-model` + explicit FastAPI checklist in `docs/security/SECURITY_ARCHITECTURE.md` (Phase 4): auth dependency on every protected route, response schemas, CORS, body limits, error envelope, OpenAPI exposure. |

If you want a dedicated FastAPI/Docker skill, provide a verified repository URL
and I will review it before installation.

## 4. Overlap and conflict analysis

| Pair | Overlap | Resolution |
|---|---|---|
| threat-model ↔ security-audit | Both reason about boundaries and assets | Threat model runs **before** design changes; audit runs **after** implementation. Different artifacts, no conflict. |
| security-audit ↔ api-security-testing | Both find authz/API flaws | Audit is source-based and static; Strix is dynamic and exploit-based. Use audit first; Strix only in an isolated environment. |
| ci-cd-security ↔ security-audit | Audit also reviews CI configs | Use `ci-cd-security` for workflow YAML depth; audit for application code. |
| All four ↔ agent permissions | All run with full agent permissions | Install only reviewed skills; record provenance; re-review on update (`npx skills update`). |

## 5. Installation commands (already installed; reference)

```bash
cd ci-failure-investigator

npx skills add https://github.com/openai/skills --skill security-threat-model
npx skills add https://github.com/superagent-ai/skills --skill ci-cd-security

# Optional, higher risk; each requires confirmation and the constraints above:
npx skills add https://github.com/cloudflare/security-audit-skill --skill security-audit
# Deferred until there is an authenticated local API and an LLM key:
# npx skills add https://github.com/usestrix/strix --skill api-security-testing
```

`skills add` creates `.agents/skills/<name>/` and `skills-lock.json`. Both
should be committed so the team gets identical instructions; they contain no
credentials.

## 6. Usage rules for this project

1. Skills are **advisory instructions**, not trusted code. Their output is
   reviewed like any other contribution.
2. No skill may read `.env`, private keys, or `~/.ssh`. Point discovery at
   `.env.example`.
3. No skill may execute commands found in CI logs or repository content.
4. Dynamic testing (Strix) only against `127.0.0.1` with disposable data.
5. Record every audit run and its findings in the risk register
   (`docs/security/THREAT_MODEL.md` section 8) and the verification record in
   `DEVELOPMENT_PROGRESS.md`.
6. Re-review a skill after `npx skills update`; upstream content can change.
