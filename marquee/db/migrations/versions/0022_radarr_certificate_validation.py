"""Radarr's connection can accept any certificate.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-21

``connections.verify_tls`` is true for every row, as before: Marquee checks the certificate
of an ``https`` address. The Settings page's "Certificate validation" switch on Radarr's
card turns it off, for a Radarr with a certificate of its own making. TMDB and fanart.tv
always validate: their rows keep it true.

The downgrade drops the column, and every certificate is checked again.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | Sequence[str] | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "connections",
        sa.Column("verify_tls", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_connections_verify_tls"), "connections", "kind = 'radarr' OR verify_tls"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_connections_verify_tls"), "connections", type_="check")
    op.drop_column("connections", "verify_tls")
