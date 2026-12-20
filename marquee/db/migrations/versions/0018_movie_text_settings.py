"""A movie's own text settings, and the text policy a run is sorted with.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-19

One table, ``movie_text_settings``: at most one row a movie, with the profile that overrides
the active one for it (null: none; set null when the profile is deleted) and its additional
allowed text (a JSON list of phrases). A row with neither is deleted, never kept. Two columns
on ``poster_runs``: ``text_policy``, the text policy the run is sorted with (what it ran
with, or what a re-sort applied), and ``resorted_at``, when it was last re-sorted. A run
made before this revision has neither, and so cannot be re-sorted.

The downgrade drops the table and both columns: every movie then follows the active
profile, and what each run was sorted with is forgotten (the run archives keep it).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018"
down_revision: str | Sequence[str] | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "movie_text_settings",
        sa.Column("movie_id", sa.BigInteger(), nullable=False),
        sa.Column("profile_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "extra_allowed",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(extra_allowed) = 'array'",
            name=op.f("ck_movie_text_settings_extra_allowed"),
        ),
        sa.ForeignKeyConstraint(
            ["movie_id"],
            ["movies.id"],
            name=op.f("fk_movie_text_settings_movie_id_movies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["text_profiles.id"],
            name=op.f("fk_movie_text_settings_profile_id_text_profiles"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("movie_id", name=op.f("pk_movie_text_settings")),
    )
    op.create_index(
        op.f("ix_movie_text_settings_profile_id"), "movie_text_settings", ["profile_id"]
    )
    op.add_column(
        "poster_runs",
        sa.Column("text_policy", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "poster_runs", sa.Column("resorted_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("poster_runs", "resorted_at")
    op.drop_column("poster_runs", "text_policy")
    op.drop_index(op.f("ix_movie_text_settings_profile_id"), table_name="movie_text_settings")
    op.drop_table("movie_text_settings")
