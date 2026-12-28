# Observability Readiness

**Status:** Application-level structured logging, correlation, health probes
and bounded Prometheus metrics are **VERIFIED COMPLETE** at code/test/CI
level. **Centralized log shipping/retention, tracing/error tracking,
alerting/dashboards, worker HTTP metrics, multi-process aggregation and
external ingress `/metrics` restriction remain ENGINEERING REQUIRED /
CONFIGURATION REQUIRED**; observability platform provider/budget is **OWNER
DECISION REQUIRED**. No hosted observability platform, alert rule, dashboard
or worker metrics endpoint exists today.

No live staging scrape/alert validation was executed in this round.

Related: [ADR-0006 Observability](../adr/0006-observability.md),
[docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md) §7,
[docs/deployment/README.md](../deployment/README.md),
[STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md),
[PRODUCTION_READINESS_MATRIX.md](../../PRODUCTION_READINESS_MATRIX.md).

## 1. Implemented and verified baseline

| Capability | Implemented behavior (inspected code) | Evidence / limit |
|---|---|---|
| Liveness probe `GET /health` | Process liveness; never touches database; returns 200 JSON safe status; used by API Compose healthcheck | Code inspected + tests; production Compose healthcheck defined. Staging host response not live-verified |
| Readiness probe `GET /health/ready` | Static `SELECT 1` against PostgreSQL; 200 or 503; no infrastructure details/exception text in body; increments readiness metric | Code/tests; Compose frontend proxies `/health/ready`. Live staging not run |
| Worker/Beat health | Compose `worker` healthcheck runs `celery inspect ping`; `beat` has no healthcheck (singleton scheduler must not scale horizontally); stale recovery via Beat schedule | Compose inspection; no target-host run |
| Structured logging | Local readable text; production JSON one object per line; `log_event` merges allowlisted lower-case safe fields, truncates values/messages, strips control chars and applies pattern secret redaction; `RequestIdFilter` attaches request id | `core/logging.py` inspected; logging tests pass in suite; CI green |
| Request/task correlation | `X-Request-ID` validated/generated and stored in context; `RequestObservabilityMiddleware` emits one structured access event/HTTP metrics (health/metrics probes excluded); Celery dispatcher propagates request id in task **headers** (not payload); worker binds request/task id and uses same formatter | Code/ADR/tests; local/CI automated tests, not staging log pipeline |
| Access/error logging safety | Label/field allowlists, bounded values, secret redaction, no query strings/headers/IPs/user IDs/tenant IDs in metrics labels and access logs; structured task logs contain safe identifiers/outcomes/counts/durations, not exception text/payloads | Code inspection + tests |
| Metrics endpoint `GET /metrics` | Dependency-free Prometheus text exposition; disabled by default in production (`404`); when enabled in production requires `METRICS_BEARER_TOKEN` (16-256 chars validated at startup, constant-time digest comparison); `Cache-Control: no-store`; no token in URL/body | `core/metrics.py`, `api/metrics.py`, config validation inspected; metrics/security tests pass; runbook documents scrape command |
| Metrics registry/labels | Thread-safe counters/gauges/histograms; bounded cardinality with fixed enums, registered route templates (never raw paths/IDs), normalized methods/status; per-metric series cap folds overflow to `other`; per-process reset on restart | Code/ADR/tests |
| Instrumented signals | HTTP request count/duration/in-flight gauge, rate-limit rejections/backend errors, readiness checks, webhook events (bounded event/outcome), investigation outcomes (inline/worker in API process only when inline; worker process metrics not exposed), logs purged count; structured logs for webhook/investigation/purge outcomes | Code/ADR/runbook series list |
| `/metrics` network exposure control | `frontend/nginx.conf` returns 404 for `/metrics`; production Compose publishes only frontend loopback 127.0.0.1:8080; API not published; metrics must be scraped from internal Docker/private network | Config tests pass; external TLS ingress not provisioned/configured, and live public `/metrics` denial not verified |
| Audit trail | Append-only audit events for sensitive actions; runtime DB role has UPDATE/DELETE/TRUNCATE revoked on `audit_logs`; admin/owner read API; audit retention/purge and owner-role separation remain separate gaps | Code/tests + historical privilege probes; not re-run here |

Production defaults: docs disabled, JSON logs, secure cookies, metrics disabled
unless explicitly enabled with bearer token.

## 2. Gaps and required work

| Gap | Current state | Required work / status |
|---|---|---|
| Centralized log shipping and retention | Logs go to container/stdout (Docker logs) with host rotation only; no shipper (Fluent Bit/Promtail/CloudWatch agent/etc.), no central search/retention/access policy | **ENGINEERING REQUIRED** + **OWNER DECISION REQUIRED** (platform/provider/retention/compliance). Choose platform, add shipping, set retention/access, verify request/task correlation searchable, no secrets shipped |
| Tracing and error tracking | No OpenTelemetry SDK/collector or Sentry/error-tracking integration; correlation is `request_id` in logs/task headers only | **ENGINEERING REQUIRED** + **OWNER DECISION REQUIRED** (data processing/provider); add tracing/error tracking or explicitly accept log/metrics baseline with residual risk |
| Alerting and dashboards | No Prometheus/Grafana/alertmanager or hosted dashboards/alerts; no alert rules for readiness failure, 5xx/429 spikes, webhook failed/error, investigation failed/stale/queue age, worker/Beat down, DB/Redis down, log volume/disk, TLS expiry, backup failure, rate-limit backend errors | **ENGINEERING REQUIRED** + **OWNER DECISION REQUIRED** (ownership/on-call/escalation). Define SLO/alerts and dashboards; verify alerts fire in staging |
| Worker HTTP metrics / multi-process aggregation | Metrics are per-process and reset on restart; API metrics only exposed via `/metrics`; Celery workers/beat serve no HTTP metrics endpoint (visible only via correlated structured logs); multiple API replicas require per-instance scraping or aggregation layer | **ENGINEERING REQUIRED**; add worker metrics endpoint/exporter or log-based alerting, decide scrape/aggregation topology |
| External `/metrics` ingress restriction | Frontend nginx returns 404; Compose loopback-only; external TLS reverse proxy/ingress not provisioned, so ingress block is not configured/verified | **CONFIGURATION REQUIRED** in staging/ingress; verify public `/metrics` denied and internal scrape works with bearer token |
| Metrics token/rotation and network policy | Static bearer token in env; rotation requires update + API restart; metrics path not covered by `/api/v1` rate-limit buckets; must be network-restricted | **CONFIGURATION REQUIRED**; restrict network/ingress, rotate token procedure in runbook, monitor token misuse; consider rate-limit/ACL at scraper/network layer |
| Beat liveness/monitoring | Beat has no Compose healthcheck; if Beat stops, stale-job recovery/purge schedules silently stop unless monitored | **ENGINEERING REQUIRED / CONFIGURATION REQUIRED**; add process/health monitoring/alerting for Beat schedule, verify recovery |
| On-call/incident ownership and runbooks | Runbook has incident checklist and common health checks; no named on-call/alert routing/severity/SLO, no dashboard links | **OWNER DECISION REQUIRED**; assign on-call/escalation, severity, response targets, alert channels |
| Live staging observability verification | Not executed: no staging host/ingress/platform credentials; app-level tests and historical local metrics smoke exist | **IMPLEMENTED — LIVE VERIFICATION PENDING**; run T0/T8 in [STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md) |

## 3. Minimal recommended production/staging baseline (for owner approval)

Not implemented; propose for owner decision and later engineering:

1. **Log shipping:** ship container stdout/stderr (and host proxy logs) to an
   approved centralized log platform with retention policy and access control;
   preserve JSON structure and `request_id`; verify secrets never ship; define
   retention (separate from sensitive CI log artifact retention).
2. **Metrics scraping:** internal Prometheus or managed scraper scrapes
   `api:8000/metrics` over private network with bearer token configured as a
   file/secret (not URL); keep `/metrics` 404 at ingress/frontend; scrape each
   API process/replica; monitor scrape target health.
3. **Alerts (minimum):**
   - readiness `/health/ready` failing or persistent 5xx/error rate;
   - API liveness/probe failures and frontend health failure;
   - worker/Beat heartbeat/absence and stale/queued investigation jobs age/failures;
   - webhook failed/error deliveries or repo delivery silence;
   - rate-limit backend Redis errors/fallback warnings;
   - database/Redis health, disk/log-volume usage, TLS certificate expiry;
   - backup job failure and missed restore drill;
   - optional security signals (auth 429 spikes, unusual audit rows).
4. **Worker/Beat observability:** either expose bounded worker metrics/exporter
   or use structured logs to drive alerts for task failures/retries/stale
   recovery/purge outcomes; add Beat heartbeat/monitoring.
5. **Tracing/error tracking:** decide whether OpenTelemetry/Sentry (or similar)
   is required; if adopted, evaluate data privacy (metadata only, redaction)
   and provider/budget first. Correlation via `request_id` is baseline only.
6. **Ownership:** document alert routes, on-call/escalation, dashboard links,
   log/metric retention and incident response in runbook; review after staging.

## 4. Staging verification checklist (blocked; not executed)

- [ ] `/health` 200 and `/health/ready` 200 through ingress; stop PostgreSQL in
      a controlled test -> `/health` remains 200, `/health/ready` 503; restore
      DB -> readiness recovers 200; verify logs/metrics record outcomes safely.
- [ ] Public `https://<staging-host>/metrics` returns 404/denied at frontend and
      external ingress; internal scrape with no/wrong token 401; good token 200
      with `Cache-Control: no-store`; no token in URL/logs/response; direct
      API port not publicly exposed.
- [ ] Verify expected metric series exist and remain bounded after varied
      requests (including unknown routes/webhook labels) without raw paths,
      IPs, secrets or user IDs; restart API and confirm per-process reset
      behavior is understood by scraper.
- [ ] Trigger webhook valid/duplicate/failed/invalid-signature cases; confirm
      metrics counters and structured logs with event/outcome only, no
      secrets/payloads.
- [ ] Trigger investigation failure/success and worker retry/recovery; confirm
      `request_id` propagates from webhook/API request into worker logs;
      confirm alerting/visibility (if platform chosen) for failure/stale job.
- [ ] Verify worker `celery inspect ping` healthcheck, Beat schedule activity
      (stale recovery/purge), and monitoring alert if Beat/worker stops.
- [ ] If centralized log/trace platform approved: verify logs searchable with
      retention/access controls, error tracking/tracing working (if chosen),
      no sensitive fields leak, alert rules trigger test notifications and
      route to owner/on-call.
- [ ] Backup failure/restore drill evidence is linked to monitoring/alerting.

## 5. Verification status summary

| Area | Status |
|---|---|
| App structured logs, redaction, request/task correlation | VERIFIED COMPLETE (code/tests/CI; not staging live) |
| Health/readiness probes and container healthchecks | VERIFIED COMPLETE for implementation; staging live verification pending |
| Prometheus `/metrics` implementation, protection, bounded labels | VERIFIED COMPLETE for API baseline; staging live scrape pending |
| External `/metrics` ingress block | CONFIGURATION REQUIRED (reference nginx blocks; external ingress not provisioned/verified) |
| Centralized log shipping/retention, tracing/error tracking, alerting/dashboards, worker metrics/multi-process aggregation | ENGINEERING REQUIRED (+ owner platform decision/credentials) |
| Platform/provider/budget/on-call ownership | OWNER DECISION REQUIRED |
| Staging observability validation (T0/T8) | Not executed — blocked by staging deployment/credentials |
