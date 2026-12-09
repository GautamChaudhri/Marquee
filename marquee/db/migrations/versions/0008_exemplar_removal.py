"""Preference events may be a ``remove``; exemplars may be ``removed``.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-09

"Stop learning from this" ends one active exemplar with an event of its own, ``remove``,
and leaves the exemplar in a state of its own, ``removed``: nothing replaced it and no
answer was undone. This widens the check constraints on ``preference_events.action`` and
``exemplars.state`` and does nothing else. The downgrade puts the old constraints back,
which fails, leaving everything as it was, while any remove event or removed exemplar is
kept.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTION_OLD = "action IN ('approval', 'override', 'rank', 'reject', 'revoke')"
_ACTION_NEW = "action IN ('approval', 'override', 'rank', 'reject', 'revoke', 'remove')"
_STATE_OLD = "state IN ('active', 'superseded', 'revoked')"
_STATE_NEW = "state IN ('active', 'superseded', 'revoked', 'removed')"


def _replace(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, condition)


def upgrade() -> None:
    _replace("preference_events", "ck_preference_events_action", _ACTION_NEW)
    _replace("exemplars", "ck_exemplars_state", _STATE_NEW)


def downgrade() -> None:
    _replace("exemplars", "ck_exemplars_state", _STATE_OLD)
    _replace("preference_events", "ck_preference_events_action", _ACTION_OLD)
