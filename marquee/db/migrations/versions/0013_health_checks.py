"""The Settings page's health check results.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-17

One table, ``health_checks``: each check's two halves (the API's checks, and the checks
that touch CUDA, run by a job in the worker's GPU child) and when each ended. The newest
few are kept. The downgrade drops the table.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "health_checks",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("gpu_job_id", sa.BigInteger(), nullable=True),
        sa.Column("api_results", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("api_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gpu_results", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("gpu_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["gpu_job_id"],
            ["jobs.id"],
            name=op.f("fk_health_checks_gpu_job_id_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_health_checks")),
    )


def downgrade() -> None:
    op.drop_table("health_checks")
