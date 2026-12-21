"""One administrator account, and whether first-run setup is finished.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-21

``accounts`` holds at most one row: the administrator's username and the scrypt hash of the
password (never the password). The browser signs in with them; the API key stays for
scripts that send it in a header.

``setup_completed_at`` is one ``app_settings`` row, written when the setup pages finish. An
installation that already holds movies was set up before this migration, so it is marked
set up here: it only has to make its account.

The downgrade drops the table and the row: the browser signs in with the API key again.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | Sequence[str] | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column(
            "password_changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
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
        sa.CheckConstraint("id = 1", name=op.f("ck_accounts_one_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
    )
    op.execute(
        """
        INSERT INTO app_settings (key, value)
        SELECT 'setup_completed_at',
               to_jsonb(to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'))
        WHERE EXISTS (SELECT 1 FROM movies)
        ON CONFLICT (key) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM app_settings WHERE key = 'setup_completed_at'")
    op.drop_table("accounts")
