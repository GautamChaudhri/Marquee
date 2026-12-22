"""Schedules against a real PostgreSQL server (see tests/conftest.py)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import Job, JobSchedule
from marquee.jobs import queue, schedules
from marquee.jobs.registry import JobContext, JobKind

pytestmark = pytest.mark.db


async def _noop(ctx: JobContext) -> None:
    return None


SYNC = JobKind("fake_sync", "network", handler=_noop, dedupe_key="fake_sync")
PLAIN = JobKind("fake_plain", "network", handler=_noop)
REGISTRY = {kind.name: kind for kind in (SYNC, PLAIN)}


def _every(minutes: float, kind: str = "fake_sync") -> schedules.Schedule:
    return schedules.Schedule("every", kind=kind, interval=lambda: timedelta(minutes=minutes))


@pytest.fixture
async def session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with create_session_factory(db_engine)() as session:
        yield session


async def _row(session: AsyncSession) -> JobSchedule | None:
    row = await session.scalar(
        select(JobSchedule).where(JobSchedule.name == "every"),
        execution_options={"populate_existing": True},
    )
    await session.commit()
    return row


async def _jobs(session: AsyncSession) -> list[Job]:
    rows = list(await session.scalars(select(Job).order_by(Job.id)))
    await session.commit()
    return rows


async def test_a_new_schedule_fires_at_once_and_then_waits(session: AsyncSession) -> None:
    before = datetime.now(UTC)
    first = await schedules.run_due(session, [_every(60)], REGISTRY)
    second = await schedules.run_due(session, [_every(60)], REGISTRY)

    (job,) = await _jobs(session)
    assert first == [job.id] and second == []
    assert (job.kind, job.dedupe_key) == ("fake_sync", "fake_sync")
    row = await _row(session)
    assert row is not None and row.last_job_id == job.id
    wait = (row.next_due_at - before).total_seconds()
    assert 3590 <= wait <= 3610


async def test_a_schedule_may_wait_one_interval_before_its_first_job(
    session: AsyncSession,
) -> None:
    waits = schedules.Schedule(
        "every",
        kind="fake_sync",
        interval=lambda: timedelta(hours=24),
        first_due="after_one_interval",
    )
    before = datetime.now(UTC)

    assert await schedules.run_due(session, [waits], REGISTRY) == []
    assert await schedules.run_due(session, [waits], REGISTRY) == []

    assert await _jobs(session) == []
    row = await _row(session)
    assert row is not None and row.last_job_id is None
    wait = (row.next_due_at - before).total_seconds()
    assert 24 * 3600 - 10 <= wait <= 24 * 3600 + 10
    # Once that interval has passed, it fires like any other.
    await session.execute(update(JobSchedule).values(next_due_at=func.now()))
    await session.commit()
    (job,) = await schedules.run_due(session, [waits], REGISTRY)
    assert [j.id for j in await _jobs(session)] == [job]


async def test_a_due_schedule_never_queues_a_second_active_job(session: AsyncSession) -> None:
    await schedules.run_due(session, [_every(60)], REGISTRY)
    await session.execute(update(JobSchedule).values(next_due_at=func.now()))
    await session.commit()

    again = await schedules.run_due(session, [_every(60)], REGISTRY)

    assert again == []
    assert len(await _jobs(session)) == 1
    row = await _row(session)
    assert row is not None and row.next_due_at > datetime.now(UTC)


async def test_it_fires_again_once_the_last_job_is_done(session: AsyncSession) -> None:
    (first,) = await schedules.run_due(session, [_every(60)], REGISTRY)
    await queue.claim(session, ["network"])
    await queue.succeed(session, first, None)
    await session.execute(update(JobSchedule).values(next_due_at=func.now()))
    await session.commit()

    (second,) = await schedules.run_due(session, [_every(60)], REGISTRY)

    assert second != first


async def test_a_kind_without_a_key_is_keyed_by_the_schedule(session: AsyncSession) -> None:
    await schedules.run_due(session, [_every(60, kind="fake_plain")], REGISTRY)

    (job,) = await _jobs(session)
    assert job.dedupe_key == "schedule:every"


async def test_an_interval_of_zero_turns_it_off(session: AsyncSession) -> None:
    assert await schedules.run_due(session, [_every(0)], REGISTRY) == []
    assert await _jobs(session) == []
    assert await _row(session) is None


async def test_an_unknown_kind_is_skipped(session: AsyncSession) -> None:
    assert await schedules.run_due(session, [_every(1, kind="nope")], REGISTRY) == []


async def test_a_shortened_interval_takes_effect(session: AsyncSession) -> None:
    await schedules.run_due(session, [_every(360)], REGISTRY)

    before = datetime.now(UTC)
    await schedules.run_due(session, [_every(1)], REGISTRY)

    row = await _row(session)
    assert row is not None
    assert (row.next_due_at - before).total_seconds() <= 61


async def test_a_long_stop_does_not_queue_a_burst(session: AsyncSession) -> None:
    await schedules.run_due(session, [_every(1)], REGISTRY)
    await session.execute(update(JobSchedule).values(next_due_at=func.now() - timedelta(hours=5)))
    await session.commit()

    before = datetime.now(UTC)
    await schedules.run_due(session, [_every(1)], REGISTRY)

    row = await _row(session)
    assert row is not None
    assert 50 <= (row.next_due_at - before).total_seconds() <= 61


def test_the_sync_schedule_follows_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    sync = next(s for s in schedules.SCHEDULES if s.name == "library_sync")
    monkeypatch.setattr(settings, "SYNC_INTERVAL_MINUTES", 7)

    assert (sync.name, sync.kind, sync.interval(), sync.first_due) == (
        "library_sync",
        "library_sync",
        timedelta(minutes=7),
        "now",
    )


def test_the_backup_schedule_follows_the_setting_and_fires_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backup = next(s for s in schedules.SCHEDULES if s.name == "db_backup")
    monkeypatch.setattr(settings, "DB_BACKUP_INTERVAL_HOURS", 6)

    assert (backup.kind, backup.interval(), backup.first_due) == (
        "db_backup",
        timedelta(hours=6),
        "now",
    )
    monkeypatch.setattr(settings, "DB_BACKUP_INTERVAL_HOURS", 0)
    assert backup.interval() == timedelta(0)


def _stored(name: str = "every", kind: str = "fake_sync") -> schedules.Schedule:
    """A schedule whose interval is the sync setting, read from the settings store."""
    return schedules.Schedule(
        name,
        kind=kind,
        interval=lambda: timedelta(hours=99),
        setting="sync_interval_minutes",
    )


async def test_a_saved_interval_is_followed_with_no_restart(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.library import app_settings

    monkeypatch.setattr(settings, "SYNC_INTERVAL_MINUTES", 360)
    await schedules.run_due(session, [_stored()], REGISTRY)
    row = await _row(session)
    assert row is not None and row.next_due_at - datetime.now(UTC) > timedelta(minutes=300)

    await app_settings.save(session, {"sync_interval_minutes": 5})
    before = datetime.now(UTC)
    await schedules.run_due(session, [_stored()], REGISTRY)
    row = await _row(session)
    assert row is not None and (row.next_due_at - before).total_seconds() <= 5 * 60 + 1

    await app_settings.save(session, {"sync_interval_minutes": 0})
    await session.execute(update(JobSchedule).values(next_due_at=func.now() - timedelta(hours=1)))
    await session.commit()
    assert await schedules.run_due(session, [_stored()], REGISTRY) == []
    assert len(await _jobs(session)) == 1


async def test_run_now_queues_once_and_does_not_move_the_due_time(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "SYNC_INTERVAL_MINUTES", 0)  # works while off, too
    due = datetime(2027, 1, 1, tzinfo=UTC)
    session.add(JobSchedule(name="every", next_due_at=due))
    await session.commit()

    first, created = await schedules.run_now(session, _stored(), REGISTRY)
    again, created_again = await schedules.run_now(session, _stored(), REGISTRY)

    assert created is True and created_again is False and again.id == first.id
    assert first.dedupe_key == "fake_sync" and first.state == "queued"
    row = await _row(session)
    assert row is not None and row.next_due_at == due
    assert len(await _jobs(session)) == 1


async def test_run_now_of_an_unknown_kind_is_refused(session: AsyncSession) -> None:
    with pytest.raises(LookupError):
        await schedules.run_now(session, _stored(kind="nope"), REGISTRY)


def test_the_poster_recovery_schedule_follows_the_setting_and_fires_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec = next(s for s in schedules.SCHEDULES if s.name == "poster_recovery")
    monkeypatch.setattr(settings, "POSTER_RECOVERY_INTERVAL_HOURS", 12)

    assert (rec.kind, rec.interval(), rec.first_due) == (
        "poster_recovery",
        timedelta(hours=12),
        "now",
    )
    monkeypatch.setattr(settings, "POSTER_RECOVERY_INTERVAL_HOURS", 0)
    assert rec.interval() == timedelta(0)


def test_the_builtin_schedules_read_the_store() -> None:
    assert [(s.name, s.setting) for s in schedules.SCHEDULES] == [
        ("library_sync", "sync_interval_minutes"),
        ("poster_recovery", "poster_recovery_interval_hours"),
        ("db_backup", "db_backup_interval_hours"),
        ("retention", "retention_interval_hours"),
    ]
    assert schedules.by_name("retention") is schedules.SCHEDULES[3]
    assert schedules.by_name("poster_recovery") is schedules.SCHEDULES[1]
    assert schedules.by_name("nope") is None


async def test_nothing_that_needs_setup_is_queued_before_it_is_finished(
    session: AsyncSession,
) -> None:
    """A sync or a recovery before setup can only fail, and counted as an issue on the first
    Library page."""
    from marquee.db.models import AppSetting
    from marquee.library.account import SETUP_KEY

    waits = replace(_every(60), needs_setup=True)
    assert await schedules.run_due(session, [waits], REGISTRY) == []
    session.add(AppSetting(key=SETUP_KEY, value="2026-12-22T00:00:00+00:00"))
    await session.commit()
    assert len(await schedules.run_due(session, [waits], REGISTRY)) == 1
    named = {s.name for s in schedules.SCHEDULES if s.needs_setup}
    assert named == {"library_sync", "poster_recovery"}


async def test_back_up_now_queues_a_manual_dump_beside_a_scheduled_one(
    session: AsyncSession,
) -> None:
    from marquee.jobs.registry import default_registry

    backup = schedules.by_name("db_backup")
    assert backup is not None
    registry = default_registry()
    (due,) = await schedules.run_due(session, [backup], registry)
    job, created = await schedules.run_now(session, backup, registry)
    assert created and job.id != due
    assert job.payload == {"kind": "manual"}
    again, created_again = await schedules.run_now(session, backup, registry)
    assert (again.id, created_again) == (job.id, False)
