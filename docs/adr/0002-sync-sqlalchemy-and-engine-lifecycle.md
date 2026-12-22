# ADR-0002: Synchronous SQLAlchemy with an application-owned engine

- **Status:** Accepted
- **Date:** 2026-11-19

## Context

FastAPI supports both `def` and `async def` handlers. SQLAlchemy 2.0 supports
sync and async engines. Choosing wrong is expensive to reverse because it
changes every repository, service and test.

Phase 1 has trivial database work (`SELECT 1`), but later phases add
transactional writes (webhook ingestion, investigation persistence) and
read-heavy analytics.

## Decision

- Use the **sync** SQLAlchemy engine and `def` route handlers.
- FastAPI runs sync handlers in a worker threadpool, so a blocking query does
  not block the event loop.
- The engine is created in the application `lifespan` and stored on
  `app.state`; it is disposed on shutdown.
- One session per request via the `get_db` dependency; no implicit commits.
- `pool_pre_ping=True` so a database restart does not poison the pool.

## Consequences

**Positive**

- Straightforward mental model: one session, one transaction, explicit commit.
- Tests can override `get_db` with a stub without any async plumbing.
- No async driver, async session, or `pytest-asyncio` complexity.
- Long CPU-bound work is moved to Celery workers anyway, so the API threadpool
  is not the bottleneck.

**Negative**

- Under very high concurrency, threadpool size bounds throughput. Mitigation:
  the default pool is configurable and the API can be scaled horizontally.
- A blocking call added to an `async def` handler would still block the loop.
  Rule: database access lives in sync handlers/services.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| Async engine (`asyncpg`/`psycopg` async) | Requires async sessions, async dependencies and async test fixtures; no measured benefit at current scale. |
| Module-level global engine | Simple, but ties engine lifetime to import time and makes tests and multiple app instances share hidden state. |
| `Base.metadata.create_all()` at startup | Hides schema drift, races across replicas, and bypasses migration review. Alembic owns the schema. |
| Connect and fail fast at startup | Turns a brief database outage into a crash loop; readiness probes already express "not ready". |

## Revisit when

- Profiling shows the threadpool is saturated by database waits.
- A workload requires thousands of concurrent long-lived database connections.
