# GitHub OAuth App, GitHub App and Webhook Setup

**Status:** Setup procedure for owner-provided external credentials.
Implementation is **IMPLEMENTED — LIVE VERIFICATION PENDING**; no real GitHub
OAuth App, GitHub App, installation or webhook delivery has been exercised in
this repository environment. Real secret values must never be placed in this
file, chat, commits, CI logs or screenshots.

Related documents:

- [STAGING_SECRETS_CHECKLIST.md](STAGING_SECRETS_CHECKLIST.md)
- [STAGING_DECISION.md](STAGING_DECISION.md)
- [ARM64_STAGING_DEPLOYMENT.md](ARM64_STAGING_DEPLOYMENT.md)
- [STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md)
- [docs/security/THREAT_MODEL.md](../security/THREAT_MODEL.md)

Use a dedicated staging OAuth App and GitHub App on a controlled test account
or organization. Do not use production credentials for staging. All
`<staging-host>` values below are placeholders; the owner-approved free
hostname format is `https://<staging-subdomain>.duckdns.org` (DuckDNS, not
created).

## 1. Code behavior this setup must satisfy

Inspected implementation facts (`backend/app/api/v1/auth.py`,
`services/auth.py`, `integrations/github_oauth.py`,
`api/v1/github_app.py`, `services/github_app.py`,
`integrations/github_app.py`, `api/v1/webhooks.py`,
`services/webhooks.py`, `security/webhooks.py`, `core/config.py`):

- **OAuth login** starts at `/api/v1/auth/github/login`, sets a short-lived
  state cookie, stores a hashed single-use state row bound to the browser, and
  redirects to GitHub with scope **`read:user user:email`** only (no `repo`
  scope; repository access comes from the GitHub App). The callback at
  `/api/v1/auth/github/callback` validates state, exchanges the code for a
  token, reads the GitHub profile/email, encrypts the OAuth token at rest with a
  key derived from `SECRET_KEY`, creates a hashed server-side session, sets an
  `HttpOnly` / `SameSite=Lax` / `Secure` (in production) session cookie, then
  redirects to `FRONTEND_URL`. Logout revokes/clears the session. Login
  endpoints return `503 oauth_not_configured` when either OAuth client setting
  is missing; setting only one is rejected at startup.
- **GitHub App installation** starts from an organization admin action
  (`POST /api/v1/organizations/{organization_id}/github/installations/start`),
  creates a single-use state row bound to the signed-in user and organization,
  sets a state cookie, and returns
  `https://github.com/apps/<slug>/installations/new?state=<state>`. GitHub
  redirects to the setup URL `/api/v1/github/install/callback` with
  `installation_id`, `setup_action` and `state`. The callback validates the
  state row/cookie, then calls GitHub `GET /user/installations` with the user's
  OAuth token to verify the user can access that installation before linking
  it. Installation IDs are sequential integers, so this ownership check is
  required and is implemented. An installation already linked to another
  organization is rejected.
- **GitHub App tokens** use an RS256 app JWT (about 9-minute TTL) built from
  `GITHUB_APP_ID` + the private key. Installation access tokens are cached in
  memory with a refresh margin (`GITHUB_TOKEN_REFRESH_MARGIN_SECONDS`), and
  API calls use bounded retries and pagination caps (50 pages, 100 items per
  page). Log downloads follow GitHub's redirect **without forwarding the
  installation token** and restrict redirects to HTTPS. Private key material is
  never logged or returned.
- **Webhook endpoint** `POST /api/v1/webhooks/github` fails closed with
  `503 webhook_not_configured` when `GITHUB_WEBHOOK_SECRET` is unset. It
  enforces the body size limit, validates content-type/headers, verifies the
  exact raw request body with HMAC-SHA256 against
  `X-Hub-Signature-256` using constant-time comparison, deduplicates by
  `X-GitHub-Delivery`, and handles each delivery transactionally. Handled
  events: `ping`, `installation`, `installation_repositories`, `workflow_run`,
  `workflow_job`; unknown events are recorded as ignored. On failed
  `workflow_run` events for monitored repositories with Celery enabled, the
  service enqueues a durable investigation after commit; malformed signed
  payloads are recorded as failed without exposing payload values. Unexpected
  errors roll back the delivery row so GitHub's retry can process it again.
- **Configuration validation** rejects production GitHub App configuration
  without a private key and `GITHUB_WEBHOOK_SECRET`; requires HTTPS for
  `GITHUB_API_BASE_URL` (loopback HTTP only for tests); validates URL/secret
  formats and hides secret values in validation errors.

## 2. Create the staging GitHub OAuth App (login only)

In GitHub: **Settings -> Developer settings -> OAuth Apps -> New OAuth App**
(or the organization equivalent for an org-owned app):

| Field | Value |
|---|---|
| Application name | e.g. `CI Failure Investigator Staging` |
| Homepage URL | `https://<staging-host>` |
| Authorization callback URL | `https://<staging-host>/api/v1/auth/github/callback` |
| Enable Device Flow | Off (not used) |

After creation, generate a client secret and place these values only in the
owner-controlled staging environment/secret store:

- `GITHUB_OAUTH_CLIENT_ID=<oauth-app-client-id>`
- `GITHUB_OAUTH_CLIENT_SECRET=<oauth-app-client-secret>`
- `GITHUB_OAUTH_REDIRECT_URI=https://<staging-host>/api/v1/auth/github/callback`
- `FRONTEND_URL=https://<staging-host>`

Notes:

- The callback URI must match exactly (scheme, host, path; no trailing slash
  mismatch). GitHub does not deliver an OAuth callback to a private/local host
  for staging validation; use the approved staging HTTPS origin.
- Keep `CORS_ALLOW_ORIGINS=[]` for the same-origin deployment
  (`frontend/nginx.conf` proxies `/api` to the API). If a separate API origin
  is ever approved, update `CORS_ALLOW_ORIGINS`, the CSP `connect-src` in
  `frontend/nginx.conf`, and rebuild the frontend with that
  `VITE_API_BASE_URL`.
- Do not add repository scopes; the code requests `read:user user:email` and
  repository access is granted through the GitHub App installation.
- A GitHub App can optionally provide its own OAuth credentials, but this
  codebase treats `GITHUB_OAUTH_CLIENT_ID/SECRET` and the GitHub App
  ID/private-key/webhook settings as separate integration settings. Use a
  dedicated OAuth App unless the owner explicitly validates a combined setup.

## 3. Create the staging GitHub App (installation, repo sync, logs)

In GitHub: **Settings -> Developer settings -> GitHub Apps -> New GitHub App**
(or organization settings). Suggested staging name:
`CI Failure Investigator Staging`.

### URLs

| Field | Value |
|---|---|
| Homepage URL | `https://<staging-host>` |
| Callback URL | not required for the implemented install flow; leave unset unless owner decides otherwise |
| Setup URL | `https://<staging-host>/api/v1/github/install/callback` |
| Request user authorization (OAuth) during installation | Off (login is the separate OAuth App flow) |
| Webhook | Active |
| Webhook URL | `https://<staging-host>/api/v1/webhooks/github` |
| Webhook secret | generate a high-entropy secret in the owner environment; store as `GITHUB_WEBHOOK_SECRET`; never reuse the OAuth client secret |

Set "SSL verification" enabled. The setup URL receives the installation
callback parameters (`installation_id`, `setup_action`, `state`); the static
`state` cookie/DB check binds it to the signed-in organization admin. GitHub
must be able to reach the webhook URL over public HTTPS.

### Repository permissions (least privilege)

Based on inspected GitHub API calls (installation info/token, installation
repository list, workflow runs/jobs, job logs), request only:

| Permission | Access | Why |
|---|---|---|
| Actions | **Read-only** | Read workflow runs, jobs and job logs; receive `workflow_run` / `workflow_job` events |
| Metadata | **Read-only** | Mandatory repository metadata access; read repository list/details |

No write permissions and no `Contents` permission are requested by the
implementation. Do not grant administration, secrets, issues, pull requests,
packages or other scopes for staging. If the owner sees GitHub requiring an
extra permission for a specific endpoint, stop and record the discrepancy
rather than broadening permissions silently.

### Subscribe to events

| Event | Purpose in code |
|---|---|
| `Installation` | Link/suspend/unsuspend/delete local installation state (`installation` event) |
| `Installation repositories` | Add/remove repositories for an existing installation (`installation_repositories`) |
| `Workflow run` | Upsert workflow runs, auto-enqueue failed monitored runs when Celery is enabled |
| `Workflow job` | Upsert workflow job state |
| `Ping` | Automatic test event; handler processes as processed/PING (no separate subscription toggle needed) |

Do not subscribe to unrelated repository events (push, issues, comments, etc.).

### Private key and app identifiers

Generate a private key in the GitHub App settings and store it outside the
repository. Record the numeric **App ID** and **App slug** from the app
settings.

Environment variables:

- `GITHUB_APP_ID=<numeric-app-id>`
- `GITHUB_APP_SLUG=<app-slug>` (used to build the install URL)
- `GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem` **preferred in
  documentation**, or `GITHUB_APP_PRIVATE_KEY=<pem>` inline
- `GITHUB_WEBHOOK_SECRET=<webhook-secret>`
- Optional tuning: `GITHUB_API_BASE_URL=https://api.github.com`,
  `GITHUB_MAX_RETRIES=3`, `GITHUB_TIMEOUT_SECONDS=10`,
  `GITHUB_TOKEN_REFRESH_MARGIN_SECONDS=300`,
  `GITHUB_INSTALL_STATE_TTL_SECONDS=600`

**Production Compose PEM mount (implemented, uncommitted pending owner
review):** `docker-compose.prod.yml` declares the file-backed Compose secret
`github_app_private_key` with host source path
`GITHUB_APP_PRIVATE_KEY_FILE` (default `/etc/cifi/github_app.pem`) and mounts
it read-only at `/run/secrets/github_app.pem` in `migrate`, `api`, `worker`
and `beat`. Those services receive
`GITHUB_APP_PRIVATE_KEY_PATH=/run/secrets/github_app.pem`.

**Host ownership and permissions (verified container identity: `10001:10001`):**
`backend/Dockerfile` creates `cifi` uid/gid `10001` and ends with
`USER 10001:10001`; `migrate`, `api`, `worker` and `beat` use that Dockerfile
with no `user:` override, so all four run as uid/gid `10001:10001`.
File-backed Compose secrets are bind mounts: Compose ignores `uid`, `gid` and
`mode` for them (those attributes are omitted from `docker-compose.prod.yml`
and must not be relied on). Host ownership/mode are authoritative.

On a standard Linux host running rootful Docker without `userns-remap`:

```bash
# Secure host directory (outside the repository)
sudo install -d -o root -g root -m 0700 /etc/cifi

# GitHub App enabled: install the real PEM without printing it, then remove source
sudo install -o 10001 -g 10001 -m 0400 /secure/path/github-app.pem /etc/cifi/github_app.pem
rm -f /secure/path/github-app.pem

# OR GitHub App intentionally disabled (GITHUB_APP_ID unset): zero-byte placeholder
sudo install -o 10001 -g 10001 -m 0400 /dev/null /etc/cifi/github_app.pem

# Verify metadata/readability only; never cat/print the key
sudo stat -c '%u:%g %a %n' /etc/cifi/github_app.pem
# Expected: 10001:10001 400 /etc/cifi/github_app.pem
sudo namei -l /etc/cifi/github_app.pem
```

Use numeric `10001:10001` ownership and mode `0400` (owner read-only; mode
`0600` also works but `0400` is least privilege). Never make a real PEM
group/world-readable. After container start, verify metadata/readability only:

```bash
$CIFI_COMPOSE exec -T api stat -c '%u:%g %a %n' /run/secrets/github_app.pem
$CIFI_COMPOSE exec -T api python -c "import os; print('readable=', os.access('/run/secrets/github_app.pem', os.R_OK))"
```

Rootless Docker or `userns-remap` maps container uid/gid `10001:10001` to a
mapped host uid/gid (commonly `subuid`/`subgid` start + `10001`, from
`/etc/subuid`, `/etc/subgid`, daemon `userns-remap` config, or the namespace
`uid_map`/`gid_map`). Own the host file by that mapped uid:gid with mode
`0400`, ensure the directory is traversable by the mapped uid/gid, and verify
with a temporary non-secret fixture before installing the real key. Do not
blindly use `10001:10001` or world-readable permissions. Docker Desktop's
file-sharing layer does not preserve standard Linux uid/gid semantics and
cannot prove Linux host isolation; validate on the target Linux host.

Mount/optional behavior:

- Keep `GITHUB_APP_PRIVATE_KEY` unset when using the mount.
- Compose interpolation/config validation succeeds even when the host file is
  absent, but container creation/`up` requires the source file to exist even
  when GitHub App credentials are intentionally unused. Compose file-backed
  secrets have no optional-file switch in the existing single-file Compose
  design; environment-sourced secrets, bind mounts or a split override file
  would change the secret-delivery contract or deployment architecture.
- **If the GitHub App is intentionally disabled** (`GITHUB_APP_ID` unset), a
  zero-byte empty host placeholder file at `GITHUB_APP_PRIVATE_KEY_FILE` with
  ownership `10001:10001` and mode `0400` (outside the repository) satisfies
  Compose's file requirement and is safe: it contains no key material, and the
  application does not read or parse the PEM path during settings validation,
  `github_app_configured` checks or `get_github_app_client` when
  `GITHUB_APP_ID` is absent. The migration job (`alembic/env.py` ->
  `get_settings()`) shares the same validation and does not read the PEM when
  `GITHUB_APP_ID` is unset. Installation endpoints remain disabled
  (`503 github_app_not_configured`). The placeholder does not validate a real
  GitHub App integration; do not generate key-shaped placeholder content. OAuth
  login works independently.
- **If the GitHub App is enabled** (`GITHUB_APP_ID` set), provide the real
  GitHub-generated PEM. Validation fails closed at startup with a clear
  `ValidationError` (without echoing key content) when the key is missing,
  unreadable, empty/whitespace-only, or invalid (not a PEM-encoded RSA private
  key); production also requires `GITHUB_WEBHOOK_SECRET`.
- Inline `GITHUB_APP_PRIVATE_KEY` through the `0600` env file remains an
  alternative for non-Compose/local runs; verify container startup with a
  temporary non-secret test value before using the real key. Do not assume
  inline newline escaping works without that verification.
- Never bake the PEM or `.env.production` into an image; both `.dockerignore`
  files exclude `.env*`, and no secret belongs in a Dockerfile, build arg,
  repository file or CI workflow. The local development stack
  (`docker-compose.yml`) does not declare this secret, so local development is
  unaffected.

Inspect `.env.example` and [STAGING_SECRETS_CHECKLIST.md](STAGING_SECRETS_CHECKLIST.md)
for the full variable contract. Configuration validates at startup: setting
`GITHUB_APP_ID` without a non-empty, readable, valid PEM-encoded RSA private key
fails validation; in production, configuring the App without
`GITHUB_WEBHOOK_SECRET` fails validation.

## 4. Installation flow and linking

1. Sign in to staging as a test user via the OAuth App.
2. Create or use an organization where the user is an admin/owner (the API
   requires the admin role to start installation and the GitHub account must
   own the installation).
3. Start installation from the frontend GitHub integration page or
   `POST /api/v1/organizations/{organization_id}/github/installations/start`.
4. Choose the test account/organization and select only controlled staging
   repositories; complete installation.
5. GitHub redirects to `https://<staging-host>/api/v1/github/install/callback`.
   The API validates state/cookie, verifies access via `/user/installations`,
   syncs installation repositories, and redirects to
   `FRONTEND_URL/organizations/<org-id>/github`.
6. Verify in staging UI/API that only the selected repositories appear, that
   `installation_id` is not linked to another organization, and that
   suspend/unsuspend/uninstall or repository removal webhooks update local
   state. Unlink from the UI removes the local installation; uninstall from
   GitHub sends the `installation` deleted event.

Ownership/security checks to test:

- Another test user who cannot access the installation cannot claim its
  numeric ID (callback must reject).
- Replaying a consumed/expired state cookie or state row fails.
- Installing into an org where the user is not an admin is rejected by the API
  authorization layer before the flow starts.
- Suspended installation sync fails safely and is recorded; unsuspend restores.

## 5. Webhook verification steps

All steps require the public HTTPS staging endpoint and the same webhook
secret configured in GitHub and the API container.

1. After creating the App, GitHub sends a `ping` delivery. Check the delivery
   response and staging webhook record/status; the endpoint should accept the
   signature and process `ping` as handled.
2. Check the **Recent Deliveries** UI for a valid delivery:
   - HTTP 2xx response, valid `X-Hub-Signature-256` checked against the raw
     body, delivery ID recorded once.
   - A redelivery of the same `X-GitHub-Delivery` is treated as an idempotent
     duplicate (no duplicate state change/investigation job).
3. Negative checks (from a controlled test client or GitHub delivery
   tooling; never print the secret or signature value in logs):
   - Missing/invalid signature -> rejected, not processed.
   - Unsigned event -> rejected (`503 webhook_not_configured` when secret is
     unset; otherwise signature failure).
   - Oversized body -> rejected before parsing.
   - Signed malformed payload -> recorded as failed delivery with field names
     only, acknowledged safely.
4. Event checks with the controlled test repository:
   - Trigger a failing workflow run: `workflow_run` event upserts the run and
     auto-enqueues an investigation when the repository is monitored and
     Celery is configured; worker completes and report appears.
   - `workflow_job` updates job state.
   - Add/remove repository from the App installation -> local repository list
     updates via `installation_repositories`.
   - Suspend/unsuspend/uninstall App -> installation state updates.
5. Log inspection: verify structured logs include event/delivery identifiers
   and outcome only, never signature, secret, tokens, raw payload, raw logs or
   private key.

## 6. Rotation, revocation and cleanup

- **Rotate webhook secret:** update GitHub App webhook secret and the owner
  secret store, redeploy/restart `api` (and `worker` if it reads settings),
  then confirm a new delivery succeeds. Old secret may be kept only as long as
  GitHub retry behavior requires.
- **Rotate OAuth client secret:** generate a new client secret in the OAuth
  App, update `GITHUB_OAUTH_CLIENT_SECRET`, restart `api`. Existing sessions
  continue until expiry/revocation; users can sign in again.
- **Rotate GitHub App private key:** generate a new key in GitHub App
  settings, deliver it to staging, restart `api`/`worker`, verify installation
  token creation, then delete the old key in GitHub.
- **Rotate `SECRET_KEY`:** invalidates sessions, CSRF tokens and encrypted
  stored GitHub OAuth tokens; users must sign in again and re-link GitHub where
  needed. Plan an announcement/maintenance window.
- **Teardown:** delete/revoke staging OAuth App and GitHub App, uninstall from
  the test account/org, remove DNS/TLS and bucket per owner decision. Do not
  leave webhook endpoints pointing at decommissioned hosts.

## 7. Verification status

| Item | Status | Evidence |
|---|---|---|
| OAuth routes, state/session handling, token encryption | IMPLEMENTED — LIVE VERIFICATION PENDING | Code inspected; integration tests use fake HTTP transports; no live GitHub login |
| GitHub App JWT, installation token cache, retries, pagination, redirect handling | IMPLEMENTED — LIVE VERIFICATION PENDING | Code inspected; unit tests with fake client/JWT test key; no live GitHub App |
| Ownership check + install callback state binding | IMPLEMENTED — LIVE VERIFICATION PENDING | Service/API code inspected; tests cover ownership conflict/state; not run against GitHub |
| Webhook signature verification, dedupe, handlers | IMPLEMENTED — LIVE VERIFICATION PENDING | Security/service code inspected; tests cover signatures/duplicates/payloads; no live delivery |
| Live setup, delivery tests and cleanup | Not executed | Blocked by staging host, DNS/TLS and owner-provisioned credentials |
