"""baseline: establish an empty migration history

This revision creates no tables. It exists so the migration pipeline can be
verified end-to-end (``alembic upgrade head`` creates ``alembic_version``)
without inventing schema that Phase 3 would immediately rewrite.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-19
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
