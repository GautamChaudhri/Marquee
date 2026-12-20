"""Poster sources: where each candidate, deployment, and exemplar came from.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-19

Runs fetch candidates from TMDB and, when switched on, from fanart.tv and Mediux. This adds
the source beside every record that names a candidate:

- ``run_candidates.provider`` (``tmdb``, ``fanart``, ``mediux``; every existing row is
  ``tmdb``), ``provider_ref`` (the source's own id for the image), ``provider_meta`` (what
  the source said about it: size, language, votes or likes, Mediux's creator and set);
- the same three on ``deployments``, kept after the run is gone (a restore has none);
- ``provider`` and ``provider_ref`` on ``exemplars`` (a seed exemplar, a library poster,
  has none);
- ``poster_runs.providers``: each source's part in the run (asked or skipped and why,
  found, downloaded, errors);
- connection kind ``fanart``, which has no address (like TMDB) and may hold a second,
  optional key (its personal key) in ``extra_secret``.

The downgrade drops the columns and refuses while a candidate, deployment, exemplar, or
connection of another source than TMDB exists: forgetting where a written poster came from
would leave a row that names a file the old code takes for TMDB's.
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

_PROVIDERS = "provider IN ('tmdb', 'fanart', 'mediux')"


def _meta() -> sa.Column:
    return sa.Column(
        "provider_meta",
        postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'{}'::jsonb"),
        nullable=False,
    )


def upgrade() -> None:
    op.add_column(
        "run_candidates",
        sa.Column("provider", sa.Text(), server_default="tmdb", nullable=False),
    )
    op.add_column("run_candidates", sa.Column("provider_ref", sa.Text(), nullable=True))
    op.add_column("run_candidates", _meta())
    op.create_check_constraint("provider", "run_candidates", _PROVIDERS)
    op.create_check_constraint(
        "provider_meta", "run_candidates", "jsonb_typeof(provider_meta) = 'object'"
    )

    op.add_column("deployments", sa.Column("provider", sa.Text(), nullable=True))
    op.add_column("deployments", sa.Column("provider_ref", sa.Text(), nullable=True))
    op.add_column("deployments", _meta())
    op.execute("UPDATE deployments SET provider = 'tmdb' WHERE source_file IS NOT NULL")
    op.create_check_constraint("provider", "deployments", _PROVIDERS)
    op.create_check_constraint(
        "provider_meta", "deployments", "jsonb_typeof(provider_meta) = 'object'"
    )

    op.add_column("exemplars", sa.Column("provider", sa.Text(), nullable=True))
    op.add_column("exemplars", sa.Column("provider_ref", sa.Text(), nullable=True))
    op.execute("UPDATE exemplars SET provider = 'tmdb' WHERE source_file IS NOT NULL")
    op.create_check_constraint("provider", "exemplars", _PROVIDERS)

    op.add_column(
        "poster_runs",
        sa.Column("providers", postgresql.JSONB(none_as_null=True), nullable=True),
    )

    op.drop_constraint(op.f("ck_connections_kind"), "connections", type_="check")
    op.drop_constraint(op.f("ck_connections_address"), "connections", type_="check")
    op.create_check_constraint("kind", "connections", "kind IN ('radarr', 'tmdb', 'fanart')")
    op.create_check_constraint(
        "address", "connections", "(kind = 'radarr') = (address IS NOT NULL)"
    )
    op.add_column("connections", sa.Column("extra_secret", sa.LargeBinary(), nullable=True))
    op.add_column(
        "connections",
        sa.Column("extra_secret_hint", sa.Text(), server_default="", nullable=False),
    )
    op.create_check_constraint(
        "extra_secret", "connections", "kind = 'fanart' OR extra_secret IS NULL"
    )


def _refuse_other_sources() -> None:
    bind = op.get_bind()
    for table in ("run_candidates", "deployments", "exemplars"):
        count = bind.scalar(
            sa.text(
                f"SELECT count(*) FROM {table} WHERE provider IS NOT NULL AND provider <> 'tmdb'"
            )
        )
        if count:
            raise RuntimeError(
                f"{count} row(s) of {table} came from fanart.tv or Mediux; the schema before "
                "0018 cannot say so. Nothing was changed."
            )
    count = bind.scalar(sa.text("SELECT count(*) FROM connections WHERE kind = 'fanart'"))
    if count:
        raise RuntimeError(
            "a fanart.tv connection is stored, which the schema before 0018 cannot hold; "
            "delete its row first. Nothing was changed."
        )


def downgrade() -> None:
    _refuse_other_sources()
    op.drop_constraint(op.f("ck_connections_extra_secret"), "connections", type_="check")
    op.drop_column("connections", "extra_secret_hint")
    op.drop_column("connections", "extra_secret")
    op.drop_constraint(op.f("ck_connections_address"), "connections", type_="check")
    op.drop_constraint(op.f("ck_connections_kind"), "connections", type_="check")
    op.create_check_constraint("kind", "connections", "kind IN ('radarr', 'tmdb')")
    op.create_check_constraint("address", "connections", "(kind = 'tmdb') = (address IS NULL)")

    op.drop_column("poster_runs", "providers")

    op.drop_constraint(op.f("ck_exemplars_provider"), "exemplars", type_="check")
    op.drop_column("exemplars", "provider_ref")
    op.drop_column("exemplars", "provider")

    for name in ("provider_meta", "provider"):
        op.drop_constraint(op.f(f"ck_deployments_{name}"), "deployments", type_="check")
    for column in ("provider_meta", "provider_ref", "provider"):
        op.drop_column("deployments", column)

    for name in ("provider_meta", "provider"):
        op.drop_constraint(op.f(f"ck_run_candidates_{name}"), "run_candidates", type_="check")
    for column in ("provider_meta", "provider_ref", "provider"):
        op.drop_column("run_candidates", column)
