# Frontend

React 19 + TypeScript + Vite single-page application for CI Failure
Investigator.

## Security model

- **Session:** the backend sets an `HttpOnly`, `SameSite=Lax` session cookie.
  The app never reads or stores it, and never writes auth data to
  `localStorage` or `sessionStorage`.
- **CSRF:** after authentication the app calls `GET /api/v1/auth/csrf` and
  keeps the returned `X-CSRF-Token` in module memory only. Every unsafe request
  (`POST`/`PATCH`/`DELETE`) sends it; a `403 csrf_failed` triggers one refresh
  and retry. The token is an HMAC of the session cookie, so it is bound to the
  session and cannot be forged by a cross-site page.
- **Untrusted content:** logs, evidence, summaries, hypotheses and repository
  metadata are rendered as React text nodes. There is no
  `dangerouslySetInnerHTML` and no HTML injection path. External links are
  allowlisted to `https://github.com` / `https://www.github.com`, avatars to
  `https://avatars.githubusercontent.com`, and installation URLs to GitHub.
- **Role gating:** mutation controls (sync, monitoring toggle, log fetch,
  investigation queue/retry, GitHub install/sync/unlink, member management)
  are disabled or hidden for roles that lack permission. The backend remains
  the authority and returns `403`/`404` independently.

## Development

Node 24 and npm 11 are used locally. From `frontend/`:

```bash
npm install
npm run dev        # http://localhost:5173, proxies /api and /health to :8000
npm run typecheck  # app + Playwright/Node config typecheck
npm run lint
npm test
npm run build      # emits dist/
```

Start the backend on `http://127.0.0.1:8000` and open
`http://localhost:5173`. Vite proxies `/api` and `/health` to the backend, so
local development is same-origin and needs no CORS entry. Set
`GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`, `GITHUB_OAUTH_REDIRECT_URI`
and `FRONTEND_URL=http://localhost:5173` in the project `.env` to enable
GitHub login (see `.env.example`).

For a deployment where the API is on a different origin, build with
`VITE_API_BASE_URL=https://api.example.com` and add the frontend origin to the
backend's `CORS_ALLOW_ORIGINS` (wildcards are rejected). The reverse proxy
serving the static build must add a restrictive CSP and security headers in
production (Phase 17).

## Pages

| Route | Purpose |
|---|---|
| `/login` | GitHub OAuth sign-in |
| `/organizations/:orgId/repositories` | Connected repositories and monitoring toggle |
| `/organizations/:orgId/repositories/:repoId` | Workflow run list, conclusion filter, GitHub sync |
| `/organizations/:orgId/repositories/:repoId/runs/:runId` | Run detail, jobs/steps, redacted log viewer, parsed signals, queued investigation status and report |
| `/organizations/:orgId/github` | GitHub App install/sync/unlink |
| `/organizations/:orgId/members` | Member roles and removal |

## Notes

- The run page polls `GET .../investigation/status` every 3 seconds while a job
  is `pending`/`queued`/`running` and refreshes the report when it completes.
- "Investigate" calls the queue endpoint; if the API reports
  `503 orchestration_not_configured` (inline mode) it falls back to the
  synchronous `/investigation` endpoint so local development stays usable.
## End-to-end tests (Playwright)

`npm run test:e2e` (or `npm run test:e2e:headed`) launches the isolated stack
through `e2e/run-e2e.mjs`:

1. Requires local PostgreSQL 16 and Redis 7 from `docker compose up -d`, the
   project-root `.env` with `DATABASE_URL`/`REDIS_URL`, and Playwright Chromium
   (`npx playwright install chromium` once).
2. Runs `backend/scripts/seed_e2e.py`, which only accepts a database name
   ending in `_e2e` or `_test` (default `cifi_e2e`), applies migrations,
   truncates/seeds fixtures with the real deterministic engine, and writes
   test-only raw session tokens to gitignored `e2e/.tmp/fixtures.json`
   (mode `600`).
3. Starts FastAPI/uvicorn on `127.0.0.1:8000` with `ORCHESTRATION_BACKEND=celery`,
   a real Celery worker (`--pool=solo`) on an isolated queue, and Vite on
   `localhost:5173`; aborts if those ports are already serving.
4. Sets the seeded sessions through Playwright's cookie jar
   (`HttpOnly`, `SameSite=Lax`) — there is no production authentication bypass.
5. Covers unauthenticated redirect to `/login`, developer monitoring toggle
   with the memory-only CSRF header, run list/filter and report rendering,
   historical comparison, log viewing/analysis, hostile log markup rendered as
   literal text, queued investigation completed by the real worker, viewer
   read-only controls, sign-out, and checks that auth/CSRF data stays out of
   web storage.
6. On success, temp tokens/logs are removed; on failure, diagnostics stay in
   `e2e/.tmp/`, while Playwright traces/screenshots go to `test-results/`
   (both gitignored).

Tests never call live GitHub, so OAuth login and real GitHub sync are covered
by backend integration tests with injected HTTP transports only. CI runs this
suite automatically in the `Playwright E2E` job; production static
hosting/CSP is checked separately by the deployment-stack smoke (unauthenticated
login/CSP browser check), while the full authenticated suite runs against the
isolated stack rather than production Compose.

Component and API-client tests under `npm test` remain fast Vitest + jsdom +
Testing Library tests with a mocked `fetch` boundary.
