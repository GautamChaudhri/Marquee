"""Notifications go to a general webhook only.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-18

The Discord destination was removed before it was used. Any ``discord`` row is deleted
first (its messages go with it, by their foreign key), then ``notification_targets.kind``
accepts ``webhook`` only. The downgrade widens the check again; deleted rows do not come
back.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_notification_targets_kind"


def upgrade() -> None:
    op.execute("DELETE FROM notification_targets WHERE kind <> 'webhook'")
    op.drop_constraint(op.f(_NAME), "notification_targets", type_="check")
    op.create_check_constraint(op.f(_NAME), "notification_targets", "kind IN ('webhook')")


def downgrade() -> None:
    op.drop_constraint(op.f(_NAME), "notification_targets", type_="check")
    op.create_check_constraint(
        op.f(_NAME), "notification_targets", "kind IN ('discord', 'webhook')"
    )
