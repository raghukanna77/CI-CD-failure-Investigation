# ADR-0001: Use a modular monolith for the MVP

- **Status:** Accepted
- **Date:** 2026-11-19
- **Deciders:** Project author

## Context

CI Failure Investigator has several distinct concerns: GitHub integration,
webhook ingestion, log processing, historical comparison, diagnosis generation,
analytics, and a dashboard. A natural reaction is to split these into services.

The project is built by one developer, has no production traffic yet, and its
domain boundaries (what an "investigation" really contains, which evidence is
useful, how comparison should work) are still being discovered. Every boundary
drawn now is likely to be wrong.

## Decision

Build a **single deployable backend** with internal package boundaries:

```
api -> services -> repositories -> models -> db -> core
```

Long-running work (Phase 5+) is offloaded to Celery workers that share the same
codebase and database, not to separate services.

## Consequences

**Positive**

- One process to run, test, deploy and debug; no network calls between modules.
- A request's transaction boundary is a normal database transaction.
- Refactoring a module boundary is a code move, not a protocol change.
- Integration tests can exercise the full path in-process.
- Celery workers import the same services, so business rules cannot drift
  between API and worker.

**Negative**

- Modules can rot into a tangle if imports are not reviewed. Mitigation:
  explicit dependency direction in `docs/architecture/overview.md`; a linter
  (`import-linter`) can enforce it later.
- One process scales as a unit. Mitigation: workers scale independently; the
  API and worker entry points are already separate processes.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| Microservices per concern | Distributed transactions, service discovery, multiple deployments and network failure handling - all cost, no benefit at this stage. |
| Serverless functions per task | Cold starts and execution time limits conflict with multi-minute log analysis; local development is harder. |
| Single flat package (no module boundaries) | Fastest to start, but routes, SQL and GitHub calls would collapse into each other. The layered packages cost almost nothing now and prevent that. |

## Revisit when

- A module needs a genuinely different scaling profile (e.g. log parsing is
  100x the API load).
- Separate teams need independent release cadence.
- A module needs a different runtime or language.
