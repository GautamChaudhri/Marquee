"""The Activity page: dismissed failures and the GPU child's state.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-18

``jobs.dismissed_at`` marks a failed job the owner set aside, so it no longer counts as an
issue; ``job_events.type`` also accepts ``dismissed``. ``worker_gpu`` is one row the worker
writes when its GPU child starts or stops. The downgrade drops the table and the column and
narrows the check again, which fails, leaving everything as it was, while a ``dismissed``
event is kept.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | Sequence[str] | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TYPES = (
    "queued",
    "started",
    "progress",
    "retry_scheduled",
    "succeeded",
    "failed",
    "cancel_requested",
    "cancelled",
    "requeued",
    "retried",
)
_NAME = "ck_job_events_type"


def _one_of(values: tuple[str, ...]) -> str:
    return f"type IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.add_column("jobs", sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_constraint(op.f(_NAME), "job_events", type_="check")
    op.create_check_constraint(op.f(_NAME), "job_events", _one_of((*_TYPES, "dismissed")))
    op.create_table(
        "worker_gpu",
        sa.Column("id", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("loaded", sa.Boolean(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_worker_gpu_one_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_worker_gpu")),
    )


def downgrade() -> None:
    op.drop_constraint(op.f(_NAME), "job_events", type_="check")
    op.create_check_constraint(op.f(_NAME), "job_events", _one_of(_TYPES))
    op.drop_table("worker_gpu")
    op.drop_column("jobs", "dismissed_at")
