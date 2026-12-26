-- Create/update the least-privilege runtime database role and grant DML only.
--
-- Run as the database owner after `alembic upgrade head` (the Compose `db-init`
-- service does this automatically). The migration role remains the owner and
-- is the only role that runs DDL; the API/worker/beat processes connect as the
-- runtime role.
--
-- `audit_logs` is append-only for the runtime role: SELECT/INSERT are granted
-- by the table-wide grant below, then UPDATE/DELETE/TRUNCATE are revoked.
--
-- Required environment variables (read with psql \getenv):
--   APP_DB_USER, APP_DB_PASSWORD, POSTGRES_DB

\set ON_ERROR_STOP on
\getenv app_user APP_DB_USER
\getenv app_password APP_DB_PASSWORD
\getenv app_db POSTGRES_DB

SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'app_user', :'app_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_user')
\gexec

SELECT format('ALTER ROLE %I WITH LOGIN PASSWORD %L', :'app_user', :'app_password')
\gexec

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE :"app_db" TO :"app_user";
GRANT USAGE ON SCHEMA public TO :"app_user";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"app_user";
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO :"app_user";

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_user";
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO :"app_user";

-- Keep migration bookkeeping and audit history out of runtime write access.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLE public.alembic_version FROM :"app_user";
REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_logs FROM :"app_user";
