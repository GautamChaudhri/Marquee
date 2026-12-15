"""Connections to outside services, with their secrets encrypted.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-15

One table, ``connections``: Radarr's and TMDB's details, which the Settings page edits.
The API key or token is stored encrypted (``secret``), with its last four characters
beside it (``secret_hint``); the last check of the connection is kept on the row. The
downgrade drops the table: the details are then read from the environment again.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "connections",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("secret", sa.LargeBinary(), nullable=False),
        sa.Column("secret_hint", sa.Text(), server_default="", nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("app_version", sa.Text(), nullable=True),
        sa.Column("folders", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
        sa.CheckConstraint("kind IN ('radarr', 'tmdb')", name=op.f("ck_connections_kind")),
        sa.CheckConstraint(
            "status IN ('connected', 'unreachable', 'key_refused', 'error')",
            name=op.f("ck_connections_status"),
        ),
        sa.CheckConstraint("name <> ''", name=op.f("ck_connections_name")),
        sa.CheckConstraint(
            "(kind = 'tmdb') = (address IS NULL)", name=op.f("ck_connections_address")
        ),
        sa.CheckConstraint(
            "(checked_at IS NULL) = (status IS NULL)", name=op.f("ck_connections_checked")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_connections")),
    )


def downgrade() -> None:
    op.drop_table("connections")
