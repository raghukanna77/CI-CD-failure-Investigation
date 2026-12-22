# Database design (implemented)

- **Status:** implemented in migration `35845be52e60_add_core_domain_schema.py`
- **Verified:** `alembic upgrade head`, `alembic downgrade base`, `alembic upgrade head`,
  `alembic check` -> "No new upgrade operations detected."
- **Models:** `backend/app/models/`
- **Tables:** 18 (plus `alembic_version`)

## Principles

- PostgreSQL 16, UTC timestamps (`timestamptz`), no naive datetimes.
- GitHub identifiers are 64-bit integers (`BIGINT`), never `INTEGER`.
- Internal primary keys are `UUID` with `server_default gen_random_uuid()`, so
  IDs are safe to expose in URLs and cannot be enumerated.
- Raw logs are **not** stored in PostgreSQL. `workflow_logs` keeps a storage
  reference, hash, size and redaction version; log bodies live in object
  storage (Phase 6).
- Enums are stored as `VARCHAR` + `CHECK` constraint (`native_enum=False`):
  adding a value is a constraint migration, not `ALTER TYPE`, and Alembic
  autogenerate handles it predictably.
- `JSONB` is used only for genuinely variable data: webhook payloads, runner
  labels, comparison details, audit context. Anything queried or constrained
  gets its own column.
- Every schema change goes through Alembic. No manual DDL.
- All timestamps are written by the database (`server_default=func.now()`),
  not by the application clock.

## Tenancy decision

The Phase 1 open question (one user per installation vs shared organisations)
was resolved as **organisation-based multi-tenancy**:

- `organizations` is the tenant boundary.
- `organization_members` maps users to organisations with a role
  (`owner`, `admin`, `developer`, `viewer`).
- `github_installations` belongs to an organisation (one org may have several).
- `repositories` belong to an installation; workflow runs, investigations and
  reports are reachable from exactly one organisation.

Every repository query takes the acting `user_id` and joins through
`organization_members` (`app/repositories/`). There is deliberately no
`get_repository(id)` helper without a user filter - that shape is what produces
IDOR bugs.

## ER diagram

```mermaid
erDiagram
    USERS ||--o{ ORGANIZATION_MEMBERS : has
    ORGANIZATIONS ||--o{ ORGANIZATION_MEMBERS : has
    ORGANIZATIONS ||--o{ GITHUB_INSTALLATIONS : owns
    GITHUB_INSTALLATIONS ||--o{ REPOSITORIES : provides
    REPOSITORIES ||--o{ WORKFLOW_RUNS : has
    WORKFLOW_RUNS ||--o{ WORKFLOW_JOBS : contains
    WORKFLOW_JOBS ||--o{ WORKFLOW_STEPS : contains
    WORKFLOW_JOBS ||--o| WORKFLOW_LOGS : stores_ref
    WORKFLOW_RUNS ||--o| INVESTIGATION_JOBS : investigated_by
    INVESTIGATION_JOBS ||--o| INVESTIGATION_REPORTS : produces
    INVESTIGATION_REPORTS ||--o{ FAILURE_CLASSIFICATIONS : classifies
    INVESTIGATION_REPORTS ||--o{ EVIDENCE_ITEMS : cites
    INVESTIGATION_REPORTS ||--o{ ROOT_CAUSE_HYPOTHESES : proposes
    ROOT_CAUSE_HYPOTHESES ||--o{ HYPOTHESIS_EVIDENCE : links
    EVIDENCE_ITEMS ||--o{ HYPOTHESIS_EVIDENCE : referenced_by
    INVESTIGATION_REPORTS ||--o{ HISTORICAL_COMPARISONS : compares
    USERS ||--o{ AUDIT_LOGS : acts
    ORGANIZATIONS ||--o{ AUDIT_LOGS : scopes
    WEBHOOK_DELIVERIES }o--|| REPOSITORIES : references_by_name
```

## Tables

### Identity and tenancy

| Table | Key columns | Constraints / indexes |
|---|---|---|
| `users` | `id` UUID PK, `github_user_id` BIGINT UNIQUE NULL, `login` VARCHAR(255) UNIQUE NOT NULL, `name`, `email`, `avatar_url`, `last_login_at` | `github_user_id` nullable until GitHub OAuth links the account |
| `organizations` | `id`, `name`, `slug` UNIQUE, `github_account_id` BIGINT UNIQUE NULL, `created_by_user_id` FK `users` ON DELETE SET NULL | Tenant boundary |
| `organization_members` | `id`, `organization_id` FK CASCADE, `user_id` FK CASCADE, `role` enum | `UNIQUE (organization_id, user_id)`; index on each FK |

### GitHub

| Table | Key columns | Constraints / indexes |
|---|---|---|
| `github_installations` | `id`, `organization_id` FK CASCADE, `installation_id` BIGINT UNIQUE, `account_login`, `account_type` enum, `suspended_at` | index on `organization_id` |
| `repositories` | `id`, `installation_id` FK CASCADE, `github_repository_id` BIGINT, `owner_login`, `name`, `full_name`, `default_branch`, `language`, `private`, `archived`, `monitoring_enabled` | `UNIQUE (installation_id, github_repository_id)`; index on `full_name` |

`private` and `monitoring_enabled` default to `true`/`false` in Python and are
`NOT NULL`; the application always supplies them on insert.

### Workflow execution

| Table | Key columns | Constraints / indexes |
|---|---|---|
| `workflow_runs` | `id`, `repository_id` FK CASCADE, `github_run_id` BIGINT, `workflow_id`, `workflow_name`, `head_branch`, `head_sha`, `event`, `status`, `conclusion`, `run_attempt` DEFAULT 1, `run_started_at`, `started_at`, `completed_at`, `duration_seconds`, `html_url`, `actor_login` | `UNIQUE (repository_id, github_run_id, run_attempt)`; indexes `(repository_id, created_at)`, `(repository_id, conclusion)` |
| `workflow_jobs` | `id`, `workflow_run_id` FK CASCADE, `github_job_id` BIGINT, `name`, `status`, `conclusion`, `started_at`, `completed_at`, `runner_name`, `runner_group_name`, `labels` JSONB | `UNIQUE (workflow_run_id, github_job_id)` |
| `workflow_steps` | `id`, `workflow_job_id` FK CASCADE, `number`, `name`, `status`, `conclusion`, `started_at`, `completed_at` | `UNIQUE (workflow_job_id, number)` |
| `workflow_logs` | `id`, `workflow_job_id` FK CASCADE UNIQUE, `storage_key`, `size_bytes`, `sha256`, `redaction_version`, `content_type`, `is_truncated`, `fetched_at`, `expires_at` | One metadata row per job log; body in object storage |

`workflow_runs.status` / `conclusion` are plain strings because GitHub adds
values over time and an unknown value must not break ingestion. A re-run
creates a new row (`run_attempt` differs) because its jobs and conclusions
differ.

### Webhooks and audit

| Table | Key columns | Constraints / indexes |
|---|---|---|
| `webhook_deliveries` | `id`, `delivery_id` VARCHAR(64) UNIQUE, `event_type`, `action`, `repository_full_name`, `payload` JSONB, `status` enum, `attempts`, `received_at`, `processed_at`, `error_message` | `UNIQUE (delivery_id)` is the idempotency key; index `(status, received_at)` |
| `audit_logs` | `id`, `organization_id` FK SET NULL, `actor_user_id` FK SET NULL, `action`, `resource_type`, `resource_id`, `ip_address` VARCHAR(45), `user_agent`, `context` JSONB, `created_at` | Append-only; index `(organization_id, created_at)`. Column is `context`, not `metadata`, to avoid colliding with SQLAlchemy's `Base.metadata` |

### Investigation

| Table | Key columns | Constraints / indexes |
|---|---|---|
| `investigation_jobs` | `id`, `workflow_run_id` FK CASCADE **UNIQUE**, `status` enum DEFAULT `pending`, `attempt` DEFAULT 0, `max_attempts` DEFAULT 3, `task_id`, `queued_at`, `started_at`, `completed_at`, `error_code`, `error_message` | `UNIQUE (workflow_run_id)` makes duplicate webhooks/tasks idempotent; index `(status, created_at)` |
| `investigation_reports` | `id`, `investigation_job_id` FK CASCADE UNIQUE, `workflow_run_id` FK CASCADE UNIQUE, `summary`, `primary_category` enum, `overall_confidence` NUMERIC(4,3), `engine_version`, `generated_at` | CHECK `overall_confidence` between 0 and 1 (NULL allowed) |
| `failure_classifications` | `id`, `investigation_report_id` FK CASCADE, `category` enum, `confidence` NUMERIC(4,3), `rule_id`, `explanation`, `is_primary` | CHECK `confidence` 0..1; index on report |
| `evidence_items` | `id`, `investigation_report_id` FK CASCADE, `source_type` enum, `evidence_type` enum, `workflow_job_id` FK SET NULL, `workflow_step_id` FK SET NULL, `workflow_log_id` FK SET NULL, `line_start`, `line_end`, `message`, `relevance` NUMERIC(4,3) | CHECK `relevance` 0..1; index on report |
| `root_cause_hypotheses` | `id`, `investigation_report_id` FK CASCADE, `rank`, `category` enum, `description`, `confidence` NUMERIC(4,3), `uncertainty_note`, `recommended_next_step` | `UNIQUE (investigation_report_id, rank)`; CHECK `confidence` 0..1 |
| `hypothesis_evidence` | `hypothesis_id` FK CASCADE, `evidence_id` FK CASCADE, `relationship` enum (`supports`/`contradicts`), `created_at` | Composite PK `(hypothesis_id, evidence_id, relationship)` - the same evidence may both support and contradict |
| `historical_comparisons` | `id`, `investigation_report_id` FK CASCADE, `baseline_workflow_run_id` FK SET NULL, `comparison_type` enum, `summary`, `details` JSONB, `limitations` | `UNIQUE (investigation_report_id, baseline_workflow_run_id)` |

## Why `investigation_jobs` and `investigation_reports` are separate

Queue state changes on every retry; the report is the immutable result. Keeping
them apart means retrying a failed job never overwrites a completed report, and
a report can be queried without loading retry bookkeeping. This is the
"queue state vs. domain result" split recommended for Celery workflows.

## Deletion policy

| Relationship | Policy | Reason |
|---|---|---|
| organization -> members / installations | `CASCADE` | Removing a tenant removes its access grants and connections |
| user -> memberships | `CASCADE` | No orphan membership rows |
| installation -> repositories | `CASCADE` | Connection removal invalidates repos |
| repository -> workflow_runs | `CASCADE` | Runs have no meaning without the repo |
| workflow_run -> jobs / investigation_job / report | `CASCADE` | Same |
| workflow_job -> steps / log metadata | `CASCADE` | Same |
| investigation_job -> report -> classifications / evidence / hypotheses / comparisons | `CASCADE` | Same |
| evidence -> hypothesis_evidence | `CASCADE` | Join rows |
| `created_by_user_id`, `actor_user_id`, `baseline_workflow_run_id`, evidence job/step/log FKs | `SET NULL` | Preserve audit/report history when the referenced row is deleted |
| `webhook_deliveries` | independent, time-based purge (Phase 6) | Audit/idempotency record |

In production, account deletion should be an explicit, audited operation rather
than a bare `DELETE`; the cascade is the database-level safety net.

## Retention (planned, Phase 6)

| Data | Retention | Mechanism |
|---|---|---|
| Raw log bodies | 30 days (configurable) | `workflow_logs.expires_at`, object-storage lifecycle rule |
| Webhook payloads | 30 days | scheduled purge job |
| Audit logs | 1 year+ | append-only, no automatic delete |
| Reports / evidence | life of the organisation | deleted only with the organisation |

## Open questions

1. **Log storage backend** - local filesystem for development, S3-compatible in
   production (Phase 6).
2. **Evidence excerpt length** - full redacted excerpt vs line range only; the
   model currently stores `message` plus line range.
3. **Retention values** - defaults above need product confirmation before
   enabling deletion jobs.
