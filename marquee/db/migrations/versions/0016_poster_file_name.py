"""The poster file name setting.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-19

Stores ``poster_file_name`` in ``app_settings``. A new installation (no movie yet) gets
``{filename}``: the poster is named after the movie file. An installation that already
holds movies gets ``poster``, the name every poster it recorded or wrote goes by, so its
files stay what Marquee looks for. A value already saved is left alone. The downgrade
deletes the row; code without the setting never reads it.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | Sequence[str] | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO app_settings (key, value)
        SELECT 'poster_file_name',
               CASE WHEN EXISTS (SELECT 1 FROM movies)
                    THEN to_jsonb('poster'::text)
                    ELSE to_jsonb('{filename}'::text) END
        ON CONFLICT (key) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM app_settings WHERE key = 'poster_file_name'")
