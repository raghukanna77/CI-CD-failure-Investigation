# ADR-0006: Structured logs, bounded metrics and task correlation

- **Status:** Accepted
- **Date:** 2026-12-26

## Context

The API and Celery workers need operational visibility without adding a large
observability dependency or creating a new data-exposure surface:

- Logs must correlate an API/webhook request with the worker task it queued,
  and must never contain tokens, cookies, raw webhook payloads, raw CI logs or
  unbounded user input.
- Operators need request rate/error/latency, rate-limit rejection, readiness,
  webhook and investigation outcome signals.
- Metrics labels are attacker-influenced if raw paths, ids or event names are
  used; unbounded labels are both a privacy leak and a memory-exhaustion risk.
- There are no hosted observability credentials (Sentry, OpenTelemetry
  collector, Grafana Cloud) in the project environment, and the deployment
  topology is not fixed until Phase 17.

## Decision

1. **Structured logging** (`app/core/logging.py`): keep the existing text
   format for local development and JSON lines in production. Add
   `log_event(logger, level, event, **fields)`; the formatter merges only
   lower-case safe field names, redacts sensitive key names, recursively
   sanitises nested mappings/lists with bounded depth/size, strips control
   characters, truncates values/messages and applies the same pattern-based
   secret redaction used for CI logs. `RequestIdFilter` attaches the current
   request id to every record.
2. **Request correlation**: `RequestIDMiddleware` validates or generates
   `X-Request-ID` and stores it in a `ContextVar`. `CeleryTaskDispatcher`
   propagates it in Celery task `headers` (not the task payload); task
   wrappers bind it with `bind_request_id` and fall back to the Celery task id
   when no valid header is present. Worker logging is configured with the same
   formatter in `build_worker_context`.
3. **Access logs and HTTP metrics**: `RequestObservabilityMiddleware` emits
   one structured `http.request.completed` event and updates HTTP counters,
   duration histogram and in-flight gauge per request. Labels are the
   normalised method, matched route template (or `unmatched`), and status
   code. Health probes and `/metrics` scrapes are skipped. No query strings,
   headers, IPs, user ids or tenant ids are logged or labelled.
4. **Metrics registry** (`app/core/metrics.py`): a small, thread-safe,
   dependency-free Prometheus text-exposition registry (counters, gauges,
   histograms) with fixed enums for domain labels and a per-metric series cap
   (overflow folds into an `other` label). Metrics are per process and reset
   on restart, like standard Prometheus client libraries.
5. **Endpoint** (`GET /metrics`): mounted at the root as an operational
   contract. Disabled in production by default (`METRICS_ENABLED` unset/false
   -> `404`); enabling it in production requires `METRICS_BEARER_TOKEN`
   (validated at startup, compared as SHA-256 digests in constant time).
   Responses use `Cache-Control: no-store` and never include the token.
   Operators are expected to restrict the endpoint at the ingress/network
   layer as well.
6. **Instrumentation**: rate-limit rejections and limiter backend errors,
   readiness outcomes, webhook outcomes (bounded event/outcome labels),
   investigation outcomes (inline/worker), and purged log counts.
7. **Tracing/error tracking**: request/task correlation plus structured
   exception logs are the baseline. A full OpenTelemetry/Sentry SDK is not
   added because there is no collector/credentials and it would add runtime
   dependencies; the logging/metrics interfaces leave room to add one later.

## Consequences

**Positive**

- One dependency-free observability baseline that works in local, test and
  production processes.
- Logs and metrics are safe by construction for untrusted input: bounded
  fields, redacted secret shapes, fixed label enums and route templates.
- API/webhook requests can be correlated with worker task logs via
  `request_id` without putting correlation data in task arguments.
- `/metrics` cannot be exposed accidentally in production without an explicit
  token.

**Negative**

- Metrics are per process; multiple API workers need per-instance scraping or
  aggregation at the monitoring layer. Celery workers do not expose an HTTP
  metrics endpoint yet; their outcomes are visible through correlated
  structured logs and the investigation outcome metric in the API process
  only when inline.
- No log shipping/retention policy, no distributed tracing spans and no
  error-tracking UI yet.
- `/metrics` is not covered by the `/api/v1` rate-limit buckets; it must be
  network-restricted at the ingress when enabled.
- Pattern-based log redaction can miss bespoke secret formats; callers must
  still avoid logging secrets.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| `prometheus_client` dependency | Adds a dependency for a small, well-understood surface; the registry is ~250 lines and keeps tests deterministic. Can be swapped later because callers use helper functions. |
| OpenTelemetry SDK + collector | No collector/credentials in the environment; heavier dependency and configuration than needed for the current single-service + worker topology. |
| Sentry SDK | Requires a DSN/account and sends data to a third party; not available locally and would need a data-processing review. |
| Raw request path as a metric label | Unbounded cardinality and leaks ids/query strings; route templates are used instead. |
| Metrics always public | Exposes operational topology and invites scraping/DoS; production defaults to disabled and requires a bearer token when enabled. |
