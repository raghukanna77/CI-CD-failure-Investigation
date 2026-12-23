# ADR-0005: React SPA, stateless per-session CSRF header, memory-only token

- **Status:** Accepted (Phase 12)
- **Date:** 2026-12-23

## Context

The backend authenticates browsers with an opaque session cookie
(`HttpOnly`, `SameSite=Lax`). A frontend is needed for repository onboarding,
run inspection, log viewing and investigation reports. Cookie-authenticated
mutations need CSRF defence beyond `SameSite=Lax`, and the browser must never
hold GitHub tokens or long-lived credentials.

## Decision

1. Build a React 19 + TypeScript + Vite SPA with React Router. No UI framework,
   no external fonts/CDNs, and no HTML injection (`dangerouslySetInnerHTML` is
   never used).
2. Derive the CSRF token as
   `HMAC-SHA256(SECRET_KEY, "csrf:" + raw_session_cookie)` so no extra server
   state or table is required and the token is bound to the exact session.
   Deliver it only in the `X-CSRF-Token` response header of an authenticated
   `GET /api/v1/auth/csrf` (`Cache-Control: no-store`).
3. Enforce it in ASGI middleware: unsafe methods with a session cookie must
   present a matching `X-CSRF-Token` header in constant time, else
   `403 csrf_failed`. The signed GitHub webhook is exempt because it
   authenticates with HMAC, not a session cookie.
4. Keep the token in module memory only; never `localStorage`/`sessionStorage`.
   On `403 csrf_failed` the client refreshes and retries once.
5. In development the Vite server proxies `/api` and `/health` to the backend
   so the browser is same-origin; separate-origin deployments must configure
   `CORS_ALLOW_ORIGINS` (wildcards rejected) and expose `X-CSRF-Token`.

## Alternatives considered

- **Double-submit cookie:** needs a JavaScript-readable cookie and is weaker
  when subdomains or cookie injection are a concern; an HMAC header bound to
  the `HttpOnly` session is simpler and stronger.
- **Server-side CSRF token table:** more state and cleanup for no gain; the
  token can be derived from the already-revoked session and a server secret.
- **Bearer token in `localStorage`:** rejected; XSS would exfiltrate a durable
  credential. The session stays `HttpOnly` and CSRF stays header-bound.
- **Next.js/SSR:** unnecessary for an authenticated internal dashboard and
  adds a second server runtime; a static SPA matches the API-first backend.

## Consequences

- Secret key rotation invalidates outstanding CSRF tokens (the client
  refreshes on the next `403`), consistent with session handling.
- Every new cookie-authenticated unsafe route gets CSRF protection
  automatically from the middleware; only non-cookie endpoints need explicit
  exemption.
- Static hosting must add a restrictive CSP/security headers in deployment
  (Phase 17); the API already sends its own headers and CSP.
