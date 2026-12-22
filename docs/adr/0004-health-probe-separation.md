# ADR-0004: Separate liveness and readiness probes

- **Status:** Accepted
- **Date:** 2026-11-19

## Context

The first instinct is a single `/health` endpoint that checks the database.
That couples two different questions:

1. *Is this process alive?* (Should the orchestrator restart it?)
2. *Can this instance serve traffic?* (Should the load balancer send requests?)

If liveness depends on PostgreSQL, a database outage makes every container
"unhealthy", the orchestrator restarts them all, and the outage becomes a crash
loop that also destroys in-flight work.

## Decision

- `GET /health` - liveness. Returns `200` with service name, version and
  environment. Never touches the database. Exposes no infrastructure details.
- `GET /health/ready` - readiness. Executes `SELECT 1`; returns `200` with
  `{"checks": {"database": "ok"}}` or `503` with the standard error envelope.
- Health routes are mounted at the root, outside `/api/v1`, because they are an
  infrastructure contract rather than versioned product API.
- Database errors are logged server-side with the exception; the response
  contains only `database_unavailable`.

## Consequences

**Positive**

- A database outage pauses traffic routing instead of triggering restarts.
- Probes cannot leak connection strings, hostnames or credentials.
- The same endpoints work for Docker, Kubernetes and any future load balancer.

**Negative**

- Two endpoints instead of one; documentation must explain the difference.
- Readiness performs a query per probe. `SELECT 1` is cheap; at high probe
  frequency this can be cached later if it ever matters.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| One `/health` that checks everything | Conflates liveness and readiness; causes restart storms. |
| `/health/db` as a third debug endpoint | Duplicates readiness and invites clients to depend on internals. |
| Deep checks (migrations, Redis, GitHub API) in readiness | A third-party outage would mark the instance unready even though it can serve most requests. Better handled by feature-level degradation. |
