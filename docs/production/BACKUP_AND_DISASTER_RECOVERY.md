# Backup and Disaster Recovery Readiness

**Status:** Manual PostgreSQL backup/restore procedure is documented and was
historically validated into a scratch database (2026-12-26); **automated
encrypted offsite backups and recurring restore drills remain ENGINEERING
REQUIRED**; RPO/RTO/retention policy is **OWNER DECISION REQUIRED**; offsite
storage/KMS/infrastructure is **INFRASTRUCTURE REQUIRED**. No backup/restore
was executed or re-verified in this round.

**Important evidence rule:** a backup command or configuration file is not
proof of recoverability. Acceptance requires an observed restore into a scratch
database, schema/head/data checks, and documented smoke checks (plus periodic
repeat drills for production). The prior verification below is historical
repository evidence, not a new test run.

Related: [docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md),
[docs/deployment/README.md](../deployment/README.md),
[S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md),
[STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md),
[PRODUCTION_READINESS_MATRIX.md](../../PRODUCTION_READINESS_MATRIX.md).

## 1. What exists and what is verified

| Asset / capability | Current state | Evidence classification |
|---|---|---|
| PostgreSQL (source of truth: tenants, installations, repositories, runs, jobs, logs metadata, reports, classifications, comparisons, evidence, hypotheses, durable investigation jobs, audit logs, alembic version) | Manual `pg_dump --no-owner` and `psql` restore commands documented in `docs/deployment/RUNBOOK.md` §3; README states a plain-SQL dump + restore into a scratch DB was verified on 2026-12-26 against the running stack: 21 tables including `alembic_version`, head `8b6f4c2a91d3` | **VERIFIED COMPLETE** for documented manual procedure (historical scratch restore evidence); **not re-executed in this round** |
| Scheduled encrypted offsite backups | None. Manual commands only; no cron/systemd/Compose sidecar/CI scheduled backup, no encryption tooling/recipient/KMS, no offsite copy, no checksum/retention automation, no failure alerting | **ENGINEERING REQUIRED** + **INFRASTRUCTURE REQUIRED** |
| Restore drills | One historical scratch restore recorded; no recurring schedule, no documented drill cadence/owners, no restore-time/RPO/RTO target agreed, no drill evidence template yet (template below) | **OWNER DECISION REQUIRED** (RPO/RTO/cadence) + **ENGINEERING REQUIRED** (automation/runbook integration) |
| Raw redacted log artifacts (`LOG_STORAGE_BACKEND=local`) | Stored in Docker named volume `log_data` mounted at `/var/lib/cifi/logs` in `api`/`worker`; **not included in `pg_dump`** | **ENGINEERING REQUIRED** for backup automation; manual volume backup plan documented here |
| Raw redacted log artifacts (`LOG_STORAGE_BACKEND=s3`) | Application objects in S3-compatible bucket; metadata/expiry in PostgreSQL; purge task deletes expired objects and metadata | **IMPLEMENTED — LIVE VERIFICATION PENDING** (no real bucket); backup/versioning/lifecycle is owner/infrastructure configuration |
| Redis | Broker + rate-limit counters only; AOF enabled in Compose (`--appendonly yes`) on `redis_data`, but **not a backup target**; PostgreSQL `investigation_jobs` is durable source of truth; Beat `recover_stale_investigations` requeues stale work | **VERIFIED COMPLETE** design for durability (recovery tests pass; Redis loss does not lose durable jobs) |
| Secrets / `SECRET_KEY` | Host `0600` env file baseline; not backed up by an approved secret manager/escrow process. **DB contains encrypted OAuth tokens derived from `SECRET_KEY`**; restoring DB without the original key makes stored tokens undecryptable. Rotating `SECRET_KEY` invalidates sessions, CSRF tokens and encrypted OAuth tokens | **ENGINEERING REQUIRED** (secret manager/escrow) + **OWNER DECISION REQUIRED** (secret storage/rotation policy) |
| Infrastructure/source artifacts | Repository + commit SHA in Git; base images digest-pinned; deployment files/nginx/proxy config on host; Docker host state; TLS certs/DNS; GitHub OAuth/App settings | Partially documented; no automated DR runbook/artifact inventory with owner sign-off (**ENGINEERING REQUIRED**) |
| Logs / audit retention | Audit logs in PostgreSQL with no automated purge; log metadata expires after `LOG_RETENTION_DAYS` and Beat purge deletes artifacts; no audit retention policy | **ENGINEERING REQUIRED** / **OWNER DECISION REQUIRED** (matrix rows) |

## 2. Disaster scenarios and current response

| Scenario | Impact | Current recovery path | Gap / owner action |
|---|---|---|---|
| Database corruption / accidental data loss | Loss of durable app/organization/installation/report/audit metadata since last backup; in-flight job state | Restore latest `pg_dump` using runbook §3; validate scratch first; re-run `db-init` after restore to restore runtime grants | Manual only; no RPO guarantee; no scheduled backup/offsite/encryption; restore window untested on staging |
| Host loss (single-host Compose) | Full outage; PostgreSQL/Redis volumes, local `log_data`, host env/proxy config lost unless backed up | Re-provision approved host from repo + owner secret store; restore Postgres backup; restore logs from volume backup/S3; run `db-init`; restart stack | No host/infra DR automation; no codified backup of env/secret store; encrypted offsite copy missing |
| S3-compatible log storage loss/misconfiguration | Redacted log artifacts unavailable for reports/re-parsing; reports themselves remain in PostgreSQL (evidence excerpts persisted) | Recreate/repair bucket/permissions; links are metadata; new logs re-downloadable via installed GitHub App; old log bodies may be unrecoverable unless bucket versioning/replication/backup enabled | Bucket versioning/backup/lifecycle is owner config; no live S3 validation |
| Local `log_data` volume loss | Redacted log artifacts unavailable; same effect as above | Restore volume from approved snapshot/backup; new downloads can recreate logs; persisted report evidence remains | No automated volume backup; single-host only; document volume backup plan below |
| Redis loss | Queue messages/rate-limit counters lost; API stays usable with in-process rate-limit fallback; durable jobs remain in Postgres | Recreate Redis (AOF volume may recover some state); restart worker/beat; Beat stale recovery requeues jobs whose lease is stale; retries bounded by `INVESTIGATION_MAX_ATTEMPTS` | Verify recovery on staging; no backup needed by design; monitor stale-job recovery |
| Lost/rotated `SECRET_KEY` | Existing sessions/CSRF tokens invalid; stored encrypted GitHub OAuth tokens undecryptable (re-login/re-link required) | Announce maintenance, rotate key in owner secret store, restart API/worker/beat, users sign in/re-link GitHub; restore requires same `SECRET_KEY` as backup if OAuth tokens should remain usable | No secret escrow/manager; owner must define backup/rotation procedure; never store key in DB backup |
| Accidental log purge / expired retention | Expired logs/metadata deleted; audit logs unaffected unless handled separately | Restore log objects from bucket versioning/volume backup if within policy and metadata restore; otherwise expired data is intentionally unrecoverable | Confirm lifecycle/versioning aligns with retention policy; no audit purge policy |
| Failed migration on deploy | New code/schema incompatible with old DB | Stop traffic; prefer forward-fix or restore pre-deploy backup into fresh DB if migration not backwards-compatible; validate backup in scratch; redeploy previous commit/image; re-run db-init | Rollback depends on source rebuild until registry/CD exists; no PITR; test on staging |
| Ransomware/compromised host/credentials | Integrity/confidentiality risk for data, logs, secrets | Isolate host, rotate all staging/production secrets and GitHub App/OAuth creds, inspect audit logs/logs as owner, restore from known-good encrypted offsite backup into clean environment | Offsite encrypted backup + clean-host DR procedure not implemented; owner/incident process required |

## 3. Backup requirements and recommended policy (owner approval required)

The owner must approve RPO/RTO and retention before provisioning automation.
Until then treat these as **proposed defaults**, not adopted commitments:

| Parameter | Proposed starting point (not approved) | Owner decision |
|---|---|---|
| PostgreSQL RPO | e.g. <= 24 hours for daily logical backups; shorter/continuous protection (WAL archiving/PITR or managed backups) if required | `<owner-approved RPO>` |
| PostgreSQL RTO | e.g. <= 4 hours for single-host restore + verification | `<owner-approved RTO>` |
| Backup frequency / retention | e.g. daily full dump, 7 daily + 4 weekly + 12 monthly; or provider-managed backup retention | `<approved schedule/retention>` |
| Encryption | Encrypted at rest and in transit using owner-approved KMS/GPG/age key; backups contain audit/tenant metadata and must be access-controlled | `<approved method/key ownership>` |
| Offsite location | Separate account/region/bucket from primary; access restricted; no public access | `<approved provider/location>` |
| Integrity/verification | Checksum on backup; automated restore into ephemeral/scratch DB on a schedule; verify table count, alembic head, row-count/data smoke, app smoke if feasible; alert on failure | `<cadence + owner>` |
| Restore drill cadence | At least before each production schema-major change and on a recurring schedule (e.g. quarterly), plus after DR process changes | `<owner-approved cadence>` |
| Audit retention | Policy for append-only `audit_logs` retention/legal hold (separate matrix row) | `<owner-approved policy>` |
| Key escrow | `SECRET_KEY` and secret store backup in approved secret manager/escrow, separate from DB backups; rotation procedure tested | `<owner-approved>` |

Do not print backup contents, dump files or secret values in logs/CI/chat.
Backup files should be created with restrictive umask (`077`) and transferred
over encrypted channels.

## 4. Safe manual procedures (existing baseline + additions)

### 4.1 PostgreSQL backup (manual baseline)

Run from repo root with the owner env file, per
[docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md) §3 (staging/production
owner-controlled environment; never paste secrets into commands):

```bash
export CIFI_ENV=.env.production
export CIFI_COMPOSE="docker compose --env-file $CIFI_ENV -f docker-compose.prod.yml"

# Back up as database owner; write to restricted, encrypted, off-host target
umask 077
$CIFI_COMPOSE exec -T postgres pg_dump -U "${POSTGRES_USER:-cifi}" \
  -d "${POSTGRES_DB:-cifi}" --no-owner > "<secure-path>/cifi-$(date -u +%Y%m%dT%H%M%SZ).sql"
# Record checksum separately (e.g. sha256sum) and encrypt before leaving host
```

The earlier runbook command uses hard-coded `-U cifi -d cifi`; if staging uses
custom `POSTGRES_USER`/`POSTGRES_DB`, substitute the actual values from the
owner environment without echoing secrets. `--no-owner` allows restore without
old owner roles; re-run `db-init` after restore so runtime grants exist.

### 4.2 Restore validation into scratch (must pass before actual restore)

```bash
# Create scratch database, restore dump, verify schema/head/counts, then drop
$CIFI_COMPOSE exec -T postgres psql -U "${POSTGRES_USER:-cifi}" -d postgres \
  -v ON_ERROR_STOP=1 -c "CREATE DATABASE cifi_restore_check"
$CIFI_COMPOSE exec -T postgres psql -U "${POSTGRES_USER:-cifi}" \
  -d cifi_restore_check -v ON_ERROR_STOP=1 -q < "<secure-path>/cifi-YYYYMMDDTHHMMSSZ.sql"
$CIFI_COMPOSE exec -T postgres psql -U "${POSTGRES_USER:-cifi}" \
  -d cifi_restore_check -At \
  -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'; SELECT version_num FROM alembic_version;"
$CIFI_COMPOSE exec -T postgres psql -U "${POSTGRES_USER:-cifi}" -d postgres \
  -v ON_ERROR_STOP=1 -c "DROP DATABASE cifi_restore_check"
```

Expected on the current schema: 21 tables including `alembic_version`, head
`8b6f4c2a91d3` (unless later migrations are applied; then expected head equals
the deployed revision). Also check row counts/sample queries for critical
tables and smoke-check with restored data in an isolated environment if
practical. A successful `psql` exit code alone is insufficient evidence;
capture outputs without secrets.

### 4.3 Actual restore (destructive; maintenance window, isolated approval)

```bash
# Stop writers/traffic first (TLS proxy traffic stopped; Compose services stopped)
$CIFI_COMPOSE stop api worker beat
# Preserve current evidence/backup if possible before destructive steps
$CIFI_COMPOSE exec -T postgres psql -U "${POSTGRES_USER:-cifi}" -d postgres \
  -v ON_ERROR_STOP=1 -c "DROP DATABASE ${POSTGRES_DB:-cifi}"
$CIFI_COMPOSE exec -T postgres psql -U "${POSTGRES_USER:-cifi}" -d postgres \
  -v ON_ERROR_STOP=1 -c "CREATE DATABASE ${POSTGRES_DB:-cifi} OWNER ${POSTGRES_USER:-cifi}"
$CIFI_COMPOSE exec -T postgres psql -U "${POSTGRES_USER:-cifi}" \
  -d "${POSTGRES_DB:-cifi}" -v ON_ERROR_STOP=1 -q < "<secure-path>/cifi-YYYYMMDDTHHMMSSZ.sql"
$CIFI_COMPOSE up -d
# Re-apply runtime grants if restore/owner changed (db-init is idempotent)
$CIFI_COMPOSE up -d db-init
```

After restore verify `migrate`/`db-init` exited 0, `/health/ready` 200, login
with a test account (requires same `SECRET_KEY` for stored OAuth tokens to
decrypt or re-link), repository/run/report reads, worker/Beat health, and log
artifacts retrieval/purge consistency. Restore of local `log_data` or S3 objects
is separate (below).

### 4.4 Log artifact backup (separate from PostgreSQL)

- **Local volume (`LOG_STORAGE_BACKEND=local`):** the `log_data` Docker named
  volume is not in `pg_dump`. If point-in-time log recovery is required, use an
  approved host/volume snapshot mechanism or an owner-approved read-only helper
  container to archive `/var/lib/cifi/logs` to encrypted offsite storage with a
  schedule/retention; test a volume restore in isolation. Never expose the
  volume or copy logs unencrypted/unredacted (stored logs are redacted at
  ingestion, but still may contain sensitive CI metadata; restrict access).
- **S3 (`LOG_STORAGE_BACKEND=s3`):** owner enables bucket versioning/lifecycle
  or replication/backup appropriate to RPO; confirm Block Public Access,
  SSE, IAM least privilege and restore path. Database metadata keys must match
  restored objects; orphaned objects/metadata should be reconciled/expired per
  policy. See [S3_STORAGE_SETUP.md](S3_STORAGE_SETUP.md).

### 4.5 Redis recovery

Redis is not backed up as source of truth. Compose has AOF volume `redis_data`,
which may reduce message loss, but do not rely on it for durable state:
PostgreSQL `investigation_jobs` is authoritative. After Redis loss/recreate:
restart `worker` and `beat`; verify Beat `recover_stale_investigations` requeues
stale/undelivered jobs; in-flight work retries up to
`INVESTIGATION_MAX_ATTEMPTS`; rate-limit counters reset (fail-open by design);
check worker/beat logs and job states. See runbook §4.

## 5. Restore drill record template and current status

Fill only with real observed drill results; do not fabricate a drill.

| Field | Value |
|---|---|
| Drill date / operator | `<YYYY-MM-DD> / <operator>` |
| Environment / commit / schema revision | `<staging/prod / <sha> / <alembic-head>>` |
| Backup artifact reference + checksum + encryption method | `<path/reference (no secrets)>` |
| Backup age / covered window | `<timestamp / RPO achieved>` |
| Restore target / method | `<scratch DB / destructive / volume / bucket>` |
| Restore duration | `<seconds/minutes vs RTO>` |
| Schema/head/table count verification | `<observed tables / revision>` |
| Data smoke checks (rows/sample queries) | `<observed results>` |
| App/worker/login smoke after restore (if performed) | `<observed results>` |
| Log artifact restore verification (local/S3) | `<result>` |
| Defects found / follow-up actions / owner sign-off | `<IDs / decisions / name/date>` |

**Current status:** This table is intentionally unfilled for the current staging
round. The only recorded historical evidence is the 2026-12-26 plain-SQL
scratch restore documented in `docs/deployment/README.md`/`RUNBOOK.md` (21
tables, head `8b6f4c2a91d3`), not re-executed here. Automated encrypted
offsite backups, scheduled restore drills, RPO/RTO sign-off, secret escrow and
log-volume backup automation remain open as listed in the matrix.
