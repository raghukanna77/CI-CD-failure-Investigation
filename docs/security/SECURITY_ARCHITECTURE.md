# Security architecture

- **Version:** 1.0
- **Date:** 2026-12-22
- **Scope:** controls implemented in the backend through Phase 3
  (authentication & authorization). Planned controls are labelled **Planned**.
- **Companion documents:** `THREAT_MODEL.md`, `SKILLS.md`.

## 1. Authentication model

**Decision: GitHub OAuth App + server-side opaque sessions. No passwords.**

Why:

- The product already requires a GitHub identity; storing passwords would add
  hashing, reset, breach and MFA burden with no benefit.
- Server-side sessions are rows in `user_sessions`, so logout, expiry and
  administrative revocation take effect immediately. A JWT cannot be revoked
  without a denylist, which reintroduces server state anyway.

### Login flow (implemented)

```
Browser ──GET /api/v1/auth/github/login──> API
  API: create random state -> store SHA-256(state) in oauth_states (10 min TTL)
       set HttpOnly cookie cifi_oauth_state (path=/api/v1/auth, SameSite=Lax)
       302 -> https://github.com/login/oauth/authorize?...&state=...
Browser ──GET /api/v1/auth/github/callback?code&state──> API
  API: compare query state with cookie state (constant time)
       atomically consume state row (UPDATE ... WHERE consumed_at IS NULL)
       exchange code for access token (server-side only)
       fetch profile, upsert user, create personal org on first login
       revoke previous session cookie if present (session fixation defence)
       insert session row with SHA-256(token), set cifi_session cookie
       302 -> FRONTEND_URL
```

Properties:

| Property | Implementation |
|---|---|
| CSRF on login | Random `state`, bound to browser cookie, single-use row, 10 min expiry |
| Code replay | `state` consumed atomically; GitHub codes are single-use |
| Session token storage | Browser: `HttpOnly`, `SameSite=Lax`, `Secure` (production / explicit), `Path=/`; DB: SHA-256 hash only |
| Session fixation | Existing session revoked on new login; new token issued |
| Session expiry | `expires_at` (default 8 h, configurable `SESSION_TTL_SECONDS`) |
| Revocation | `POST /api/v1/auth/logout` sets `revoked_at` and clears cookie; lookup rejects revoked/expired rows |
| GitHub token handling | Access token used once to read profile, never stored or logged; repository access comes from GitHub App installations (Phase 4) |
| Unconfigured OAuth | Endpoints return `503 oauth_not_configured`; no insecure fallback |
| Error handling | GitHub failures map to `502 upstream_error` without echoing upstream bodies or tokens |

**Not implemented / accepted for now:** PKCE is not used (GitHub's OAuth web
flow does not require it for confidential clients; the client secret stays
server-side). CSRF tokens for state-changing API requests are not implemented;
`SameSite=Lax` blocks cross-site POSTs in modern browsers, but a dedicated
CSRF token is **Planned** with the frontend (Phase 12) before cookie-auth
mutations are exposed to browsers. Rate limiting on login/callback is
**Planned** (Phase 11/15).

## 2. Authorization model (implemented)

Tenant boundary = `organizations`. Users join via `organization_members` with
one of four roles. Role checks live in `app/security/permissions.py`; routes
depend on `require_organization_role(minimum)` or
`require_repository_role(minimum)` in `app/api/deps.py`.

### Role matrix

| Action | Viewer | Developer | Admin | Owner |
|---|---|---|---|---|
| View org, members, repositories, runs, investigations | yes | yes | yes | yes |
| Toggle repository `monitoring_enabled` | no | yes | yes | yes |
| Change member role to viewer/developer | no | no | yes | yes |
| Change member role to admin/owner | no | no | no | yes |
| Modify/remove an admin or owner | no | no | no | yes |
| Remove viewer/developer | no | no | yes | yes |
| Demote/remove the last owner | no | no | no | no (`409`) |

### Tenant isolation rules

1. Every read/write helper in `app/repositories/` takes the acting `user_id`
   and joins through `organization_members`. There is no unfiltered
   `get_repository(id)`.
2. `require_organization_role` returns `404` when the user has no membership,
   and `403` only when the user is a member with an insufficient role. This
   avoids leaking the existence of other tenants' objects.
3. Repository access resolves the repository and its owning installation in one
   scoped query; the role is then checked against the owning organisation.
4. Request schemas use `extra="forbid"` and contain only mutable fields, so
   `installation_id`, `github_repository_id`, `organization_id` or ownership
   fields cannot be mass-assigned.

Tests: `backend/tests/integration/test_authorization.py` (anonymous access,
cross-tenant 404s for org/member/repo endpoints, every role boundary, last-owner
protection, mass-assignment rejection) and `test_auth.py` (login, state
validation/replay/expiry, session expiry, revocation, forged cookie, fixation).

## 3. Transport and HTTP hardening (implemented)

| Control | Detail |
|---|---|
| Security headers | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin` |
| CSP | `default-src 'none'; frame-ancestors 'none'` on API responses; docs pages excluded |
| HSTS | `max-age=63072000; includeSubDomains` when `ENVIRONMENT=production` |
| CORS | Deny-by-default; explicit origin allowlist via `CORS_ALLOW_ORIGINS`; `*` rejected at startup because credentials are allowed |
| Request IDs | `X-Request-ID` accepted only if `[A-Za-z0-9._-]{1,64}`, otherwise generated; echoed on all responses including 404/413; attached to log records via `ContextVar` |
| Body limit | `MAX_REQUEST_BODY_BYTES` (default 1 MB); checks `Content-Length` and counts chunked bytes; returns `413` envelope |
| Docs exposure | `/docs`, `/redoc`, `/openapi.json` disabled by default in production; `DOCS_ENABLED` overrides |
| Error responses | Uniform envelope; validation errors stripped to location/message/type; unexpected exceptions return generic 500 and are logged server-side |
| Secrets | `DATABASE_URL` and `GITHUB_OAUTH_CLIENT_SECRET` are `SecretStr`; settings validation uses `hide_input_in_errors=True` |

## 4. Database security (implemented)

- All application SQL goes through SQLAlchemy Core/ORM parameter binding.
- Constraints enforce invariants in the database: unique webhook delivery IDs,
  one investigation job per run attempt, confidence/relevance range checks,
  enum check constraints, foreign-key cascades.
- Session and OAuth-state tokens stored only as SHA-256 hashes.
- PostgreSQL runs in Docker bound to `127.0.0.1:5432` for local development.
- **Planned (Phase 17):** separate least-privilege runtime DB role vs migration
  role; TLS to PostgreSQL; encrypted backups.

## 5. Planned controls (not implemented yet)

| Area | Control | Phase |
|---|---|---|
| CSRF | Per-session CSRF token for browser mutations | 12 |
| Rate limiting | Redis-backed limits on login, callbacks, webhooks, API | 11/15 |
| GitHub App | App JWT, short-lived installation tokens kept server-side, never in API schemas | 4 |
| Webhooks | HMAC-SHA256 verification over raw body, constant-time compare, delivery dedupe | 5 |
| Logs | Secret redaction before storage, ANSI stripping, size caps, safe archive handling | 6/7 |
| Investigation | Deterministic engine authoritative; LLM adapter has no tools and only sees redacted evidence | 10 |
| Containers | Non-root, read-only rootfs, `cap_drop: ALL`, Trivy scans | 17 |
| CI/CD | Gitleaks, Semgrep, Bandit, pip-audit, npm audit, Dependabot, pinned Actions | 18 |

## 6. Verification commands

```bash
cd backend
uv run ruff check app tests
uv run mypy app
uv run pytest                       # skips DB tests without TEST_DATABASE_URL
TEST_DATABASE_URL=... uv run pytest # full suite
uv run --with pip-audit pip-audit
uvx bandit -r app
```
