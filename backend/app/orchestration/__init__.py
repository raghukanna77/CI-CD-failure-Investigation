"""Background orchestration (Celery + Redis broker).

Redis carries queued task messages only; PostgreSQL remains the source of truth
for investigation job state, reports and audit-adjacent metadata. Workers are
idempotent and safe to redeliver.
"""
