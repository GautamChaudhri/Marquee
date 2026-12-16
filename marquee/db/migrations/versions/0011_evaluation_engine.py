"""The engine values a blind evaluation ran with.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-15

One column, ``evaluations.engine`` (jsonb, nullable): the engine values every masked run of
the evaluation used, as the worker hands them to the GPU child (the engine fields and the
text mode). It is recorded when the evaluation is queued, so a save on the Settings page
while it runs cannot mix two configurations. The evaluations before it have none: they ran
with the code's defaults. The downgrade drops the column.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "evaluations",
        sa.Column("engine", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("evaluations", "engine")
