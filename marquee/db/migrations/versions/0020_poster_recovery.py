"""Deployments may be a ``recover``: automatic restoration of a missing deployed poster.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-19

When Radarr upgrades a movie and replaces its folder, the poster Marquee deployed goes with
it. The ``poster_recovery`` job puts that poster back from its deployed backup and records
the write in ``deployments`` with ``action = 'recover'``, preserving who initiated the
original deploy (``owner`` or ``policy``) and where the poster came from (``provider``,
``provider_ref``, ``provider_meta``), and keeping ``restores_deployment_id`` null (it does
not undo an earlier deployment).

This widens ``ck_deployments_action`` to include ``recover``. The downgrade removes any
saved ``poster_recovery_interval_hours`` setting and ``poster_recovery`` schedule row, then
puts the old constraint back, which fails cleanly while any ``recover`` deployment exists.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0020"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTION_OLD = "action IN ('deploy', 'restore')"
_ACTION_NEW = "action IN ('deploy', 'restore', 'recover')"


def _replace(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, condition)


def upgrade() -> None:
    _replace("deployments", "ck_deployments_action", _ACTION_NEW)


def downgrade() -> None:
    op.execute("DELETE FROM app_settings WHERE key = 'poster_recovery_interval_hours'")
    op.execute("DELETE FROM job_schedules WHERE name = 'poster_recovery'")
    _replace("deployments", "ck_deployments_action", _ACTION_OLD)
