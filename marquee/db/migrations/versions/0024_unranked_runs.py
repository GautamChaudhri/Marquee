"""Unranked runs: the run type, its two answers, and the type a deployment came from.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-23

A run may be ``unranked``: its posters are fetched and grouped by design, and nothing is
checked or ranked.

- ``poster_runs.run_type`` (``ranked``, ``unranked``); every existing run is ``ranked``, and a
  masked run always is.
- ``preference_events.action`` may be ``select`` (the owner chose a poster of an unranked run)
  or ``dismiss`` (none is wanted).
- ``deployments.run_type``: the type of the run a deployed poster came from, kept after the run
  is gone. An existing deploy whose run is still there is ``ranked``; any other row has none.

The downgrade refuses while an unranked run, an answer of one, or a deployment from one exists:
the schema before this would take them for ranked ones.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | Sequence[str] | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RUN_TYPES = "run_type IN ('ranked', 'unranked')"
_ACTION_OLD = "action IN ('approval', 'override', 'rank', 'reject', 'revoke', 'remove')"
_ACTION_NEW = (
    "action IN ('approval', 'override', 'rank', 'reject', 'revoke', 'remove', 'select', 'dismiss')"
)


def _actions(condition: str) -> None:
    name = op.f("ck_preference_events_action")
    op.drop_constraint(name, "preference_events", type_="check")
    op.create_check_constraint(name, "preference_events", condition)


def upgrade() -> None:
    op.add_column(
        "poster_runs", sa.Column("run_type", sa.Text(), server_default="ranked", nullable=False)
    )
    op.create_check_constraint("run_type", "poster_runs", _RUN_TYPES)
    op.create_check_constraint("masked_ranked", "poster_runs", "NOT masked OR run_type = 'ranked'")
    _actions(_ACTION_NEW)
    op.add_column("deployments", sa.Column("run_type", sa.Text(), nullable=True))
    # run_id is cleared when a run is deleted, so a row that still names one has its run.
    op.execute(
        "UPDATE deployments SET run_type = 'ranked' WHERE action = 'deploy' AND run_id IS NOT NULL"
    )
    op.create_check_constraint("run_type", "deployments", _RUN_TYPES)


def downgrade() -> None:
    bind = op.get_bind()
    for table, condition in (
        ("poster_runs", "run_type = 'unranked'"),
        ("preference_events", "action IN ('select', 'dismiss')"),
        ("deployments", "run_type = 'unranked'"),
    ):
        count = bind.scalar(sa.text(f"SELECT count(*) FROM {table} WHERE {condition}"))
        if count:
            raise RuntimeError(
                f"{count} row(s) of {table} belong to unranked runs, which the schema before "
                "0024 cannot say. Nothing was changed."
            )
    op.drop_constraint(op.f("ck_deployments_run_type"), "deployments", type_="check")
    op.drop_column("deployments", "run_type")
    _actions(_ACTION_OLD)
    op.drop_constraint(op.f("ck_poster_runs_masked_ranked"), "poster_runs", type_="check")
    op.drop_constraint(op.f("ck_poster_runs_run_type"), "poster_runs", type_="check")
    op.drop_column("poster_runs", "run_type")
