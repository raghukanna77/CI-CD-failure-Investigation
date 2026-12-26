# Security policy

## Supported versions

CI Failure Investigator is under active development on the `main` branch. Only
the latest commit on `main` receives security fixes; there are no maintained
release branches yet.

## Reporting a vulnerability

Please **do not open a public GitHub issue** for a suspected vulnerability or
include secrets, tokens or personal data in a public report.

Use GitHub's private vulnerability reporting / draft security advisory flow for
this repository:

- <https://github.com/raghukanna77/CI-CD-failure-Investigation/security/advisories/new>

If private reporting is unavailable to you, contact the repository owner
through GitHub with a minimal description and request a private channel.

Include, where possible:

- affected component/path (backend, frontend, deployment/Compose, CI workflow)
  and the commit or version you tested;
- reproduction steps, preconditions and security impact;
- any suggested fix or mitigation;
- redacted evidence only; never send live credentials or production data.

This is a best-effort open-source project: reports are reviewed as time allows
and there is no formal response SLA. Please allow time for a fix before public
disclosure.

## Safe testing

- Test only against a local, disposable deployment with synthetic/test data
  (the local Compose stack or a temporary fake `.env.production`).
- Do not test against third-party accounts, shared infrastructure, production
  systems or data you do not own or have written permission to test.
- Do not run denial-of-service, spam or destructive tests against public
  services; keep proof-of-concept payloads minimal.
- Never attach real credentials, session cookies, private keys or `.env` files.

## Scope

In scope: application code in `backend/` and `frontend/`, Dockerfiles and
Compose configuration, `infrastructure/`, and CI/CD workflows under `.github/`.

Out of scope or already documented:

- Vulnerabilities in third-party dependencies without a project-specific
  exploit path (report upstream; Dependabot and `pip-audit`/`npm audit`/Trivy
  track advisories).
- Findings that require capabilities explicitly out of the current threat model
  or controls listed as **Planned** in
  [docs/security/THREAT_MODEL.md](docs/security/THREAT_MODEL.md) and
  [docs/security/SECURITY_ARCHITECTURE.md](docs/security/SECURITY_ARCHITECTURE.md)
  (for example external TLS/WAF provisioning, a managed secret manager, branch
  protection settings or image signing/registry controls that require
  repository/infrastructure owner access). Reports that improve those planned
  controls are still welcome.
- Missing production credentials/configuration that only cause the documented
  safe failure mode (for example `503 oauth_not_configured`).

## Security documentation

- [Threat model](docs/security/THREAT_MODEL.md) — assets, trust boundaries,
  threats, implemented controls and **Planned** gaps.
- [Security architecture](docs/security/SECURITY_ARCHITECTURE.md) — auth,
  authorization, CSRF, webhook, tenancy, rate-limit, observability, deployment
  and CI/CD controls with verification records.
- [Deployment security notes](docs/deployment/README.md) and
  [runbook](docs/deployment/RUNBOOK.md) — hardening, TLS/ingress guidance,
  backup/restore and incident procedures.
- [Agent skills policy](docs/security/SKILLS.md) — constraints for advisory
  security skills.
