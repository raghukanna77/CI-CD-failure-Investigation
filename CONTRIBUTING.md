# Contributing

Thanks for considering a contribution to CI Failure Investigator. This guide
covers the repository workflow, local checks and documentation expectations.

## Ground rules

- **Never commit real credentials or customer data.** `.env` and `.env.*` are
  git-ignored (except `.env.example`); use placeholder values and local
  disposable data. If a secret is committed, treat it as compromised and
  rotate it.
- **Keep investigations deterministic and evidence-backed.** The engine must
  work without an LLM. Any future optional LLM adapter may only explain
  extracted evidence; it must never invent evidence, execute instructions found
  in logs, or override deterministic classification/comparison/hypotheses.
- **Do not claim unverified behaviour.** Controls that are not implemented must
  be labelled **Planned** in docs; external flows that need credentials/services
  you do not have belong under "Not verified" / staging follow-ups.
- **Report security issues privately**, following [SECURITY.md](SECURITY.md),
  instead of opening a public issue with exploit details.

## Branch and commit workflow

- Keep `main` stable and releasable. Work on short-lived branches:
  `feature/<topic>`, `fix/<topic>`, `docs/<topic>` or `chore/<topic>`.
- Use [Conventional Commits](https://www.conventionalcommits.org/) with clear
  scopes, for example `feat(api): ...`, `fix(webhooks): ...`, `docs(readme): ...`
  or `ci: ...`.
- Keep commits focused. Inspect what you stage (`git status`, `git diff`,
  `git diff --cached`) and do not use blind `git add .`.
- Do not commit generated or local-only files: `.env*` (except `.env.example`),
  `backend/.venv/`, `frontend/node_modules/`, `frontend/dist/`,
  `frontend/test-results/`, `frontend/playwright-report/`,
  `frontend/e2e/.tmp/`, caches or coverage output.

## Local development setup

Follow the [README quickstart](README.md#local-setup):

```bash
cp .env.example .env && chmod 600 .env   # edit local placeholder passwords
docker compose up -d                     # PostgreSQL 16 + Redis 7 on loopback
cd backend && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
# second terminal
cd frontend && npm install && npm run dev
```

Requirements: Python 3.13 via `uv`, Node 24/npm 11, Docker Engine with Compose
v2, and Git. `gh` is optional.

## Checks before opening a pull request

Run the checks relevant to your change; CI runs all of them on pushes and pull
requests to `main` (see [docs/ci-cd/README.md](docs/ci-cd/README.md)).

```bash
# Backend
cd backend
uv run ruff format --check app tests scripts
uv run ruff check app tests scripts
uv run mypy app
uv lock --check
uv run alembic upgrade head && uv run alembic check
uv run python scripts/export_openapi.py ../docs/api/openapi.json
set -a && . ../.env && set +a
export TEST_DATABASE_URL="${DATABASE_URL%/*}/cifi_test"
uv run pytest -o addopts="" -q

# Frontend
cd ../frontend
npm run typecheck
npm run lint
npm test
npm run build
npm audit --audit-level=high
npm run test:e2e   # isolated seeded stack; requires local Compose PostgreSQL/Redis + Chromium
```

Security scans run in CI (Gitleaks full history, Semgrep, Bandit, pip-audit,
npm audit, Trivy HIGH/CRITICAL image scans + CycloneDX SBOM); local
reproduction commands are in [docs/ci-cd/README.md](docs/ci-cd/README.md) and
[docs/deployment/README.md](docs/deployment/README.md).

## Database and API changes

- Schema changes require an Alembic migration. Never rely on
  `Base.metadata.create_all()` at runtime; verify migrations with
  `uv run alembic upgrade head` and `uv run alembic check`.
- Regenerate the committed OpenAPI snapshot after route/schema changes with
  `uv run python scripts/export_openapi.py ../docs/api/openapi.json` and update
  [docs/api/README.md](docs/api/README.md) for new or changed endpoints.
- Add new settings to `backend/app/core/config.py`, `.env.example` and the
  configuration tables/docs with safe defaults and validation.

## Documentation

- Update [README.md](README.md), the relevant `docs/` guide,
  [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) and [CHANGELOG.md](CHANGELOG.md)
  when behaviour, configuration, deployment, security posture or verification
  results change.
- Keep relative Markdown links valid and code fences balanced. Relative links
  and code fences across the project docs are checked by
  `backend/tests/unit/test_repo_docs_quality.py`.
- Security docs must distinguish implemented controls from **Planned** controls
  and record real verification evidence only.

## Pull request checklist

- [ ] Branch name and commit messages follow the conventions above.
- [ ] No secrets, `.env` files, tokens or local-only paths are committed.
- [ ] Relevant backend/frontend/E2E/docs checks pass locally or in CI.
- [ ] Migrations and OpenAPI snapshot are updated when needed.
- [ ] Docs/CHANGELOG/DEVELOPMENT_PROGRESS reflect the change honestly, with
      unimplemented or external-credential-dependent behaviour marked
      **Planned** / not verified.
