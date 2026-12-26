"""Tenant-scoped audit log queries."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.audit import AuditLog


def list_audit_logs(session: Session, organization_id: uuid.UUID, *, limit: int) -> list[AuditLog]:
    statement = (
        select(AuditLog)
        .where(AuditLog.organization_id == organization_id)
        .options(joinedload(AuditLog.actor))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
    )
    return list(session.scalars(statement).unique().all())
