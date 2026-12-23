"""Add failure_count to investigation_jobs for bounded retries.

Revision ID: 8b6f4c2a91d3
Revises: d72dbc5f7c30
Create Date: 2026-12-23 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8b6f4c2a91d3"
down_revision: str | None = "d72dbc5f7c30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "investigation_jobs",
        sa.Column("failure_count", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("investigation_jobs", "failure_count")
