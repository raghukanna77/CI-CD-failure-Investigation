# S3-Compatible Log Storage Setup

**Status:** Adapter is **IMPLEMENTED — LIVE VERIFICATION PENDING**; no real
S3/MinIO/R2 bucket, credentials or encryption policy has been provisioned or
tested in this repository environment. Bucket provisioning is
**INFRASTRUCTURE REQUIRED** / **CONFIGURATION REQUIRED**.

The owner has finalized the staging storage choice: a **private Cloudflare R2
bucket** on the ₹0/month Always Free budget, with synthetic test data only. The
R2-specific configuration and compatibility notes are documented below; R2 is
**not operationally verified** until the live save/read/delete/purge checks in
section 4 run against the owner's bucket. Ordinary AWS S3/MinIO defaults are
preserved unchanged.

Related: [STAGING_DECISION.md](STAGING_DECISION.md),
[STAGING_SECRETS_CHECKLIST.md](STAGING_SECRETS_CHECKLIST.md),
[STAGING_INTEGRATION_TEST_PLAN.md](STAGING_INTEGRATION_TEST_PLAN.md),
[BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md),
[docs/deployment/RUNBOOK.md](../deployment/RUNBOOK.md).

## 1. What the implementation actually does

Inspected code: `backend/app/storage/logs.py`,
`backend/app/services/workflow_logs.py`, `backend/app/orchestration/tasks.py`,
`backend/app/core/config.py`, `backend/Dockerfile`, `.env.example`.

| Property | Implemented behavior | Verified in this round? |
|---|---|---|
| Storage backends | `LOG_STORAGE_BACKEND=local` (atomic `0600` files under a root) or `s3` | Code/tests exist; local server smoke historical; no live replay |
| Dependency packaging | `boto3>=1.35,<2.0` is an optional `s3` extra; backend Docker image runs `uv sync --frozen --no-dev --extra s3`, so the same image supports S3 | Static code/Dockerfile inspection; no live S3 call |
| Client construction | `boto3.client("s3", use_ssl=..., region_name=..., endpoint_url=..., aws_access_key_id=..., aws_secret_access_key=...)`. If access key/secret are both omitted, boto3's default credential chain can be used (e.g. instance role); if one is set without the other, startup validation rejects it. Missing `boto3` or bucket produces a safe storage error, not a crash with secret details | Code inspection; fake-client tests only |
| Bucket/key safety | `LOG_S3_BUCKET` required when backend is `s3`. Application-generated keys (e.g. `repos/<repository-id>/jobs/<job-id>.log`) are validated (`^[A-Za-z0-9][A-Za-z0-9._/-]{0,1023}$`, no traversal/absolute/empty segments) and prefixed by `LOG_S3_PREFIX` (default `logs`, stripped of surrounding slashes). Clients never choose keys; API responses do not expose storage keys | Code inspection and validation tests |
| Content | Logs are sanitized/redacted **before** storage (`sanitize_log`); only redacted text is written to object storage. PostgreSQL stores metadata and the storage key, never raw log bodies. `ContentType` is `text/plain; charset=utf-8` | Code inspection/tests |
| Encryption | When `LOG_S3_SERVER_SIDE_ENCRYPTION=true` (app default), `put_object` sends `ServerSideEncryption="AES256"` (SSE-S3). **KMS CMK / SSE-KMS is not implemented** in the adapter/config. For the approved Cloudflare R2 profile set `LOG_S3_SERVER_SIDE_ENCRYPTION=false`: R2 does not implement the SSE-S3 `x-amz-server-side-encryption` PutObject header but encrypts all objects at rest automatically with AES-256 using Cloudflare-managed keys | Code inspection; not tested against real S3/MinIO/R2 |
| R2 SDK checksum compatibility | Pinned `boto3`/`botocore` `1.45.6` defaults to `when_supported` request checksum calculation/response validation, which adds a full-object CRC-32 checksum for `PutObject`. Cloudflare R2's S3 compatibility table lists CRC-32 as supported for composite checksums, not full-object checksums. The staging R2 profile sets `AWS_REQUEST_CHECKSUM_CALCULATION=when_required` and `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required` so botocore only computes/validates checksums when an operation requires it. If live R2 testing still fails, a separate approved code change can pass an explicit `botocore.config.Config(...)`; no source change was made here | Configuration docs/tests; live R2 behavior **not verified** |
| TLS endpoint | `LOG_S3_USE_SSL` defaults true; config validation requires `LOG_S3_ENDPOINT_URL` to start with `https://` (loopback `http://127.0.0.1` / `http://localhost` allowed only for local object storage) | Code/tests |
| Read/size bounds | Reads use `LOG_RESPONSE_MAX_BYTES` for API responses; parsing is bounded (`LOG_MAX_LINES`, `LOG_PARSE_MAX_LINE_CHARS`); fetch/storage enforces `LOG_MAX_BYTES`/`LOG_MAX_LINES` | Code inspection; fake tests |
| Retention / purge | At download, `expires_at = fetched_at + LOG_RETENTION_DAYS` is stored with metadata. Celery Beat runs `purge_expired_logs` on `LOG_PURGE_INTERVAL_MINUTES`, deleting up to `LOG_PURGE_BATCH_SIZE` per batch for at most `LOG_PURGE_MAX_BATCHES` batches. If object deletion fails, `LogStorageError` keeps the metadata row so a later run retries; successful delete removes metadata. Reads of expired logs return safe not-found/missing behavior and parsing notes expired logs | Code/tests; not exercised against a real bucket or Beat schedule |
| Failure semantics | Storage exceptions map to safe `LogStorageError` messages; no credentials/keys in error messages. Download pipeline redacts in memory and bounds size; upstream failures handled by service errors | Code inspection/tests |

Limitations / design choices to preserve:

- The adapter does **not** create buckets, apply public-access blocks,
  lifecycle policies, versioning or IAM policies. These are owner/infrastructure
  responsibilities (these instructions never make a bucket public).
- The adapter does not support customer-managed KMS keys (`SSEKMSKeyId`) or a
  configurable algorithm beyond the bool `LOG_S3_SERVER_SIDE_ENCRYPTION`.
- Object keys are not listed or enumerated by the application; purge deletes
  keys known from PostgreSQL metadata. Orphaned objects from crashes between
  upload and metadata commit are not automatically reconciled; lifecycle rules
  can be used by the owner as a backstop.
- Local mode on a single host uses the `log_data` Docker volume shared by
  `api` and `worker`; it is not suitable for multi-host without shared storage.
- Redis does not store logs; PostgreSQL does not store log bodies.

## 2. Owner prerequisites (placeholders only)

Before configuring staging:

- [x] Owner decision: staging uses a private **Cloudflare R2** bucket on the
      ₹0/month Always Free budget. (No bucket is provisioned yet.)
- [ ] Provision a dedicated non-production private R2 bucket
      `<staging-logs-bucket>` in the owner's Cloudflare account. Do **not**
      enable `r2.dev` public development access or a public custom domain;
      keep the bucket private.
- [ ] Provision an R2 S3 API token scoped to the staging bucket with Object
      Read & Write permission, and record its Access Key ID / Secret Access Key
      and account ID only in the host secret store. Never commit or print them.
- [ ] Confirm encryption expectations: R2 encrypts all objects at rest
      automatically with AES-256; set `LOG_S3_SERVER_SIDE_ENCRYPTION=false`
      so the adapter does not send the unsupported SSE-S3 request header. If
      SSE-KMS/CMK is required, that remains a separate code change.
- [ ] Confirm the R2-specific SDK checksum settings
      (`AWS_REQUEST_CHECKSUM_CALCULATION=when_required`,
      `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required`) are set in the
      production env file, and verify real R2 `PutObject`/`GetObject`/
      `DeleteObject` behavior (not yet tested).
- [ ] Decide lifecycle/backup policy for log objects and whether it aligns with
      `LOG_RETENTION_DAYS` (default 30). The database purge deletes current
      objects; versioning would retain noncurrent versions until a lifecycle
      rule expires them.
- [ ] Use `LOG_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com`
      and `LOG_S3_REGION=auto` for a standard R2 bucket. If a
      jurisdiction-specific R2 bucket is created, use Cloudflare's
      corresponding jurisdiction endpoint.
- [ ] Ensure outbound HTTPS from the staging host/containers to the R2 endpoint
      is allowed; no inbound bucket access is needed.

Illustrative IAM policy actions (restrict `Resource` to
`arn:aws:s3:::<bucket>/<prefix>/*`; implementation only calls `GetObject`,
`PutObject`, `DeleteObject`; bucket-level `s3:ListBucket` is not required by
the adapter and should not be granted unless the owner's lifecycle/ops tools
need it):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "StagingLogObjectsOnly",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::<staging-logs-bucket>/<prefix>/*"
    }
  ]
}
```

This snippet is a planning starting point, not a provisioned policy; adapt and
review for the chosen provider (AWS S3, MinIO, R2, etc.) before applying. Use
TLS (`LOG_S3_ENDPOINT_URL=https://...`, `LOG_S3_USE_SSL=true`).

## 3. Staging configuration

### 3.1 Approved Cloudflare R2 profile

Set in the owner-controlled staging env/secret store (never commit values; see
[STAGING_SECRETS_CHECKLIST.md](STAGING_SECRETS_CHECKLIST.md)):

```dotenv
LOG_STORAGE_BACKEND=s3
LOG_S3_BUCKET=<staging-logs-bucket>
LOG_S3_PREFIX=logs
LOG_S3_REGION=auto
LOG_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com
LOG_S3_ACCESS_KEY_ID=<r2-access-key-id>
LOG_S3_SECRET_ACCESS_KEY=<r2-secret-access-key>
LOG_S3_USE_SSL=true
# R2 encrypts objects at rest automatically with AES-256 and does not
# implement the SSE-S3 PutObject header; keep SSE-S3 disabled for R2.
LOG_S3_SERVER_SIDE_ENCRYPTION=false
# R2 does not support full-object CRC-32 checksums; only send/validate
# checksums when the AWS SDK operation requires them.
AWS_REQUEST_CHECKSUM_CALCULATION=when_required
AWS_RESPONSE_CHECKSUM_VALIDATION=when_required
LOG_RETENTION_DAYS=30
```

Why the R2-specific values are required:

- **`LOG_S3_SERVER_SIDE_ENCRYPTION=false`** — when true (the app default), the
  adapter sends `ServerSideEncryption="AES256"`, which becomes the
  `x-amz-server-side-encryption` header on `PutObject`. Cloudflare R2's S3 API
  compatibility table lists that header as not implemented for `PutObject`.
  R2 already encrypts all objects at rest with AES-256 using Cloudflare-managed
  keys, so object encryption at rest is retained without the unsupported
  header. Do not change the global app default: AWS S3/MinIO deployments keep
  SSE-S3 enabled by default.
- **`AWS_REQUEST_CHECKSUM_CALCULATION=when_required`** and
  **`AWS_RESPONSE_CHECKSUM_VALIDATION=when_required`** — the pinned
  `boto3`/`botocore` `1.45.6` defaults compute/validate checksums
  `when_supported`. For `PutObject`, botocore adds a full-object CRC-32
  checksum (`x-amz-checksum-crc32`). R2's compatibility table lists CRC-32 as
  supported for composite checksums, not full-object checksums. Setting both
  to `when_required` avoids the unsupported full-object checksum path while
  preserving normal SDK signing and operations.

Production Compose passes these settings into the backend containers through
`x-backend-env` (`api`/`worker`/`beat`) using pass-through defaults that match
the existing app/SDK defaults (`LOG_S3_SERVER_SIDE_ENCRYPTION=true`,
`when_supported`), so non-R2 deployments are unaffected. The settings also
remain available to `migrate` via `env_file`.

### 3.2 Ordinary AWS S3 / MinIO profile (defaults preserved)

```dotenv
LOG_STORAGE_BACKEND=s3
LOG_S3_BUCKET=<staging-logs-bucket>
LOG_S3_PREFIX=logs
LOG_S3_REGION=<region>
# Leave unset for AWS S3; HTTPS required for non-loopback custom endpoints:
# LOG_S3_ENDPOINT_URL=https://<s3-endpoint>
# Use either an instance role (omit both key vars) or a paired key/secret:
LOG_S3_ACCESS_KEY_ID=<access-key-id>
LOG_S3_SECRET_ACCESS_KEY=<secret-access-key>
LOG_S3_USE_SSL=true
LOG_S3_SERVER_SIDE_ENCRYPTION=true
LOG_RETENTION_DAYS=30
```

The application default for `LOG_S3_SERVER_SIDE_ENCRYPTION` remains `true`, and
the AWS SDK checksum defaults (`when_supported`) remain unchanged unless the
R2 profile overrides them.

For local development against a loopback MinIO instance, `LOG_S3_ENDPOINT_URL`
may be `http://127.0.0.1:<port>` only if explicitly approved for local testing;
never expose the object store publicly. The production Compose image already
installs `boto3`; for local host runs without the image, use
`uv sync --frozen --extra s3` in `backend/`.

Startup validation (`backend/app/core/config.py`) enforces:

- `LOG_S3_BUCKET` is set when `LOG_STORAGE_BACKEND=s3`;
- `LOG_S3_ENDPOINT_URL`, if set, starts with `https://` or loopback HTTP;
- `LOG_S3_ACCESS_KEY_ID` and `LOG_S3_SECRET_ACCESS_KEY` are set together;
- secret values are `SecretStr`, validation error messages hide values.

## 4. Staging verification procedure (not executed)

Run after staging is approved/provisioned; capture redacted evidence only.
Never print access keys, secret keys or raw log content containing secrets.

1. **Startup/config:** start the approved staging stack; confirm `api` and
   `worker` logs show no credential/error exposure and containers are healthy.
   Confirm `LOG_STORAGE_BACKEND=s3` is actually in effect (e.g. via an approved
   read-only config check; never dump environment values).
2. **Save path:** sync a controlled workflow run with a failure and confirm:
   - object appears under the bucket/prefix at a server-generated key pattern
     `repos/<uuid>/jobs/<uuid>.log`;
   - object `Content-Type` is `text/plain; charset=utf-8`;
   - for R2, the upload succeeds without the unsupported SSE-S3 request
     header and objects show Cloudflare R2's automatic at-rest encryption;
     for AWS S3/MinIO with SSE-S3 enabled, the object reports `AES256`;
   - PostgreSQL `workflow_logs` row stores metadata and storage key only, not
     raw log body;
   - stored object content is redacted (inject/verify a test secret shape in a
     controlled test log is redacted before storage; do not use a real secret).
3. **Read path:** open the log via the API/UI; verify response is bounded,
   redacted, no storage key leaked in API response, and missing/expired logs
   return safe errors.
4. **Purge path:** create/identify an expired log metadata row in staging
   (safe test data) or wait/trigger the purge task via Beat/Celery; verify the
   object is deleted from the bucket and metadata removed; simulate delete
   failure/permission error and confirm metadata is retained for retry and the
   failure is logged safely without secrets.
5. **Bucket security:** for R2, confirm no `r2.dev` public URL or public custom
   domain is enabled, the bucket has no public access, and the API token is
   scoped to the staging bucket; for AWS S3/MinIO, confirm Block Public
   Access/private policy and least-privilege credentials for the intended
   bucket/prefix.
6. **Failure/Unexpected:** stop network access to the endpoint or use a
   wrong bucket in an isolated test; confirm API returns safe errors, no
   credentials appear in logs, and existing metadata remains consistent.
7. **Backup/lifecycle:** verify the bucket's versioning/lifecycle/backup policy
   matches the owner-approved plan; record how log objects are recovered
   separately from PostgreSQL backups (see
   [BACKUP_AND_DISASTER_RECOVERY.md](BACKUP_AND_DISASTER_RECOVERY.md)).

Acceptance criteria: save/read/delete/retention work on real S3-compatible
storage; server-side encryption is observed; metadata-only DB storage is
confirmed; bucket is private; stored content is redacted; purge retries safely;
no secret appears in logs/API/images/committed files. Until this runs, the
matrix row remains **IMPLEMENTED — LIVE VERIFICATION PENDING**.

## 5. Verification status

| Check | Status | Evidence / limit |
|---|---|---|
| S3 adapter, key validation, SSE-S3 request, optional dependency packaging | IMPLEMENTED — LIVE VERIFICATION PENDING | Unit tests with fake boto3 client; code/static inspection; not exercised against real S3/MinIO/R2 |
| `boto3` in backend runtime image | IMPLEMENTED / static | Backend Dockerfile runs `uv sync --frozen --no-dev --extra s3`; no image build in this round (Docker daemon stopped) |
| Cloudflare R2 profile settings (`LOG_S3_SERVER_SIDE_ENCRYPTION=false`, SDK checksum env vars) | CONFIGURED IN COMPOSE/`.env.example` — LIVE VERIFICATION PENDING | Pass-through settings in `x-backend-env` preserve AWS S3/MinIO defaults (`true`, `when_supported`); static deployment tests added; no real R2 request executed |
| Real bucket provisioning, private policy, encryption, lifecycle | Not executed | Owner Cloudflare R2 bucket/API token not provisioned; credentials absent |
| Real save/read/delete/purge/retry drill | Not executed | Blocked by staging deployment and R2 bucket; must verify put/get/delete with pinned botocore and R2 checksum behavior |
