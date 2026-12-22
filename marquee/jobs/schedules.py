"""Schedules: work the worker queues by itself, at an interval.

The schedules are declared here, in code, with their intervals in the settings store
(``library/app_settings.py``: saved on the Settings page, else the environment); the
``job_schedules`` table holds only when each is next due. A schedule seen for the first time
is due at once (a sync or a recovery: once first-run setup is finished, since neither can do
anything before), unless it says to wait one whole interval first (retention does, so that
starting an updated installation never deletes anything before its owner has looked). When
one is due, its job is queued under a dedupe key (so a schedule never
has two jobs queued or running) and its due time moves on by the interval, in one
transaction. An interval of 0 turns a schedule off, and a shortened interval takes effect
within one new interval. A save that turns a schedule on from off moves its due time one
interval ahead (the store does it), and :func:`run_now` queues a schedule's job at once
without moving its due time.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from functools import partial
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.models import Job, JobSchedule
from marquee.jobs import queue
from marquee.jobs.registry import JobKind, Registry
from marquee.library import account, app_settings

logger = logging.getLogger(__name__)

MANUAL_DUMP: dict[str, Any] = {"kind": "manual"}
"""The ``db_backup`` payload of a dump asked for with "Back up now"."""


@dataclass(frozen=True)
class Schedule:
    name: str
    kind: str
    interval: Callable[[], timedelta]
    """The interval with nothing saved on the Settings page."""
    payload: dict[str, Any] = field(default_factory=dict)
    first_due: Literal["now", "after_one_interval"] = "now"
    """When a schedule seen for the first time is due: at once, or one interval later."""
    setting: str | None = None
    """The settings store's key for the interval, read on every check so a save on the
    Settings page takes effect without a restart. ``None``: :attr:`interval` alone."""

    by_hand: dict[str, Any] | None = None
    """The payload when the owner asks for the job (:func:`run_now`); ``None``: the same."""
    needs_setup: bool = False
    """Whether the job can do nothing until first-run setup is finished (it reads the library
    folders or Radarr). It is not queued before, and is due at once after."""

    async def current_interval(self, session: AsyncSession) -> timedelta:
        if self.setting is None:
            return self.interval()
        return await app_settings.interval_of(session, self.setting)


def _builtin(name: str, **kwargs: Any) -> Schedule:
    key = app_settings.INTERVAL_OF_SCHEDULE[name]
    return Schedule(
        name,
        kind=name,
        interval=partial(app_settings.fallback_interval, key),
        setting=key,
        **kwargs,
    )


SCHEDULES: tuple[Schedule, ...] = (
    _builtin("library_sync", needs_setup=True),
    _builtin("poster_recovery", needs_setup=True),
    _builtin("db_backup", by_hand=MANUAL_DUMP),
    # Never at once: an updated installation deletes nothing before its owner has looked.
    _builtin("retention", first_due="after_one_interval"),
)


def by_name(name: str, schedules: Sequence[Schedule] = SCHEDULES) -> Schedule | None:
    return next((schedule for schedule in schedules if schedule.name == name), None)


def _dedupe_key(schedule: Schedule, kind: JobKind) -> str:
    return kind.dedupe_key_for(schedule.payload) or f"schedule:{schedule.name}"


async def run_now(
    session: AsyncSession, schedule: Schedule, registry: Registry
) -> tuple[Job, bool]:
    """Queue ``schedule``'s job at once under its dedupe key, whether or not the schedule
    is on; its due time does not move. Returns the job and whether it is new (``False``:
    one was already queued or running, and that one is returned). A schedule whose job
    differs when asked for by hand (:attr:`Schedule.by_hand`) queues that one, under a key of
    its own. It commits."""
    kind = registry.get(schedule.kind)
    if kind is None:
        raise LookupError(f"no job kind {schedule.kind}")
    key = _dedupe_key(schedule, kind)
    if schedule.by_hand is not None:
        key = f"{key}:by_hand"
    payload = schedule.payload if schedule.by_hand is None else schedule.by_hand
    job, created = await queue.add_job(session, kind, payload, dedupe_key=key)
    await session.commit()
    logger.info(
        "SCHEDULE | %s: run now: %s job %d",
        schedule.name,
        "queued" if created else "already active:",
        job.id,
    )
    return job, created


async def run_due(
    session: AsyncSession, schedules: Sequence[Schedule], registry: Registry
) -> list[int]:
    """Queue the job of every schedule that is due; returns the ids of the jobs it queued."""
    queued: list[int] = []
    set_up = await account.setup_complete(session)
    await session.commit()
    for schedule in schedules:
        if schedule.needs_setup and not set_up:
            continue
        interval = await schedule.current_interval(session)
        kind = registry.get(schedule.kind)
        if interval <= timedelta(0) or kind is None:
            await session.commit()
            continue
        first = func.now() if schedule.first_due == "now" else func.now() + interval
        await session.execute(
            insert(JobSchedule)
            .values(name=schedule.name, next_due_at=first)
            .on_conflict_do_nothing()
        )
        await session.execute(
            update(JobSchedule)
            .where(
                JobSchedule.name == schedule.name,
                JobSchedule.next_due_at > func.now() + interval,
            )
            .values(next_due_at=func.now() + interval)
        )
        due = (
            await session.execute(
                select(JobSchedule.next_due_at, func.now())
                .where(JobSchedule.name == schedule.name, JobSchedule.next_due_at <= func.now())
                .with_for_update()
            )
        ).first()
        if due is None:
            await session.commit()
            continue
        due_at, now = due
        job, created = await queue.add_job(
            session,
            kind,
            schedule.payload,
            dedupe_key=_dedupe_key(schedule, kind),
        )
        # Keep the cadence, but never queue a burst to catch up after a long stop.
        next_due = due_at + interval if due_at + interval > now else now + interval
        await session.execute(
            update(JobSchedule)
            .where(JobSchedule.name == schedule.name)
            .values(next_due_at=next_due, last_job_id=job.id)
        )
        await session.commit()
        logger.info(
            "SCHEDULE | %s: %s job %d; next due %s",
            schedule.name,
            "queued" if created else "already active:",
            job.id,
            next_due.isoformat(),
        )
        if created:
            queued.append(job.id)
    return queued
