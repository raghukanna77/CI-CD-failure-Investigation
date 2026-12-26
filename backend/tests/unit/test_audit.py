"""Unit tests for audit row sanitisation and bounds."""

from __future__ import annotations

import uuid

import pytest

from app.models.audit import AuditLog
from app.services.audit import MAX_USER_AGENT_LENGTH, record_audit


class _FakeSession:
    def __init__(self) -> None:
        self.rows: list[AuditLog] = []

    def add(self, row: AuditLog) -> None:
        self.rows.append(row)


def test_record_audit_sanitises_text_and_context() -> None:
    db = _FakeSession()
    actor_id = uuid.uuid4()
    org_id = uuid.uuid4()
    row = record_audit(
        db,  # type: ignore[arg-type]
        action="test.action",
        organization_id=org_id,
        actor_user_id=actor_id,
        resource_type="workflow_run",
        resource_id="x" * 200,
        ip_address="1.2.3.4" * 20,
        user_agent="Agent\r\nInjected\t" + "u" * (MAX_USER_AGENT_LENGTH + 50),
        context={
            "flag": True,
            "count": 3,
            "id": actor_id,
            "long": "v" * 500,
            "nested": {"a": [1, 2, {"deep": "x"}]},
            "unsupported": object(),
        },
    )
    assert row in db.rows
    assert row.action == "test.action"
    assert row.organization_id == org_id
    assert row.actor_user_id == actor_id
    assert row.resource_id is not None and len(row.resource_id) == 64
    assert row.ip_address is not None and len(row.ip_address) == 45
    assert row.user_agent is not None and len(row.user_agent) == MAX_USER_AGENT_LENGTH
    assert "\n" not in row.user_agent
    assert row.context is not None
    assert row.context["flag"] is True
    assert row.context["id"] == str(actor_id)
    assert len(row.context["long"]) == 256
    assert row.context["unsupported"] == "[unsupported]"


def test_record_audit_truncates_oversized_context() -> None:
    db = _FakeSession()
    row = record_audit(
        db,  # type: ignore[arg-type]
        action="test.action",
        context={f"k{i}": "v" * 250 for i in range(32)},
    )
    assert row.context == {"truncated": True}


def test_record_audit_rejects_missing_or_oversized_action() -> None:
    db = _FakeSession()
    with pytest.raises(ValueError):
        record_audit(db, action="")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        record_audit(db, action="a" * 129)  # type: ignore[arg-type]
