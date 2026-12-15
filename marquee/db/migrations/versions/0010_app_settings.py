"""Settings saved on the Settings page.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-15

One table, ``app_settings``: a value per key, for the settings the Settings page edits
(the deploy policy, new-movie runs, the three schedule intervals, the dumps kept, and the
retention days). A key with no row takes its value from the environment or the code's
default. The downgrade drops the table: every setting is then read from the environment
again.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_app_settings")),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
