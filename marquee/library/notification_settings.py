"""The seven notification events, each a switch: store and resolver.

Kept in the ``app_settings`` table under keys of their own: a saved
value wins, else the default here (no environment setting). The five problems default to
on, the two activities to off. A save is all or nothing, under the same save lock.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.models import AppSetting
from marquee.library.app_settings import SAVE_LOCK, SettingError

EVENT_FAILED_RUN = "failed_run"
EVENT_FAILED_WRITE = "failed_write"
EVENT_FAILED_BACKUP = "failed_backup"
EVENT_LOST_CONNECTION = "lost_connection"
EVENT_WORKER_STOPPED = "worker_stopped"
EVENT_READY_FOR_REVIEW = "ready_for_review"
EVENT_POLICY_WRITE = "policy_write"

PROBLEMS: tuple[str, ...] = (
    EVENT_FAILED_RUN,
    EVENT_FAILED_WRITE,
    EVENT_FAILED_BACKUP,
    EVENT_LOST_CONNECTION,
    EVENT_WORKER_STOPPED,
)
ACTIVITIES: tuple[str, ...] = (EVENT_READY_FOR_REVIEW, EVENT_POLICY_WRITE)
EVENTS: tuple[str, ...] = PROBLEMS + ACTIVITIES

DEFAULTS: dict[str, bool] = {event: event in PROBLEMS for event in EVENTS}
"""The one place the defaults live: problems on, activities off."""

PREFIX = "notify_"


LABELS: dict[str, str] = {
    EVENT_FAILED_RUN: "Failed run",
    EVENT_FAILED_WRITE: "Failed poster write",
    EVENT_FAILED_BACKUP: "Failed backup",
    EVENT_LOST_CONNECTION: "Lost connection",
    EVENT_WORKER_STOPPED: "Worker stopped",
    EVENT_READY_FOR_REVIEW: "Ready for review",
    EVENT_POLICY_WRITE: "Poster deployed by policy",
}
"""Each switch's name on the Notifications tab, for the message of a refused value."""


def key_of(event: str) -> str:
    return f"{PREFIX}{event}"


def validate(event: str, value: Any) -> bool:
    if event not in DEFAULTS:
        raise SettingError(event, "Unknown event")
    if not isinstance(value, bool):
        raise SettingError(event, f"{LABELS[event]}: On or off")
    return value


async def read_all(session: AsyncSession) -> dict[str, bool]:
    """Every switch: saved, else its default. A stored value this code refuses falls back."""
    rows = await session.execute(
        select(AppSetting.key, AppSetting.value).where(
            AppSetting.key.in_([key_of(event) for event in EVENTS])
        )
    )
    found = dict(DEFAULTS)
    for key, value in rows:
        event = key.removeprefix(PREFIX)
        if isinstance(value, bool):
            found[event] = value
    return found


async def enabled(session: AsyncSession, event: str) -> bool:
    value = await session.scalar(select(AppSetting.value).where(AppSetting.key == key_of(event)))
    return value if isinstance(value, bool) else DEFAULTS[event]


async def save(session: AsyncSession, changes: Mapping[str, Any]) -> dict[str, bool]:
    """Save any subset of the switches, all or nothing, and return every switch."""
    checked = {event: validate(event, value) for event, value in changes.items()}
    if checked:
        await session.execute(select(func.pg_advisory_xact_lock(SAVE_LOCK)))
        for event, value in checked.items():
            await session.execute(
                insert(AppSetting)
                .values(key=key_of(event), value=value)
                .on_conflict_do_update(
                    index_elements=[AppSetting.key],
                    set_={"value": value, "updated_at": func.now()},
                )
            )
        await session.commit()
    return await read_all(session)
