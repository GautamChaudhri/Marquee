"""The titles TMDB lists for a movie.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-27

``movies.tmdb_titles`` keeps the original title, the countries of origin, and the alternative
titles as TMDB gives them, for the text gate (``marquee/pipeline/title_aliases.py``). It is empty
for every movie until the next library sync asks TMDB for them. The downgrade drops them; a sync
fetches them again.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: str | Sequence[str] | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("movies", sa.Column("tmdb_titles", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("movies", "tmdb_titles")
