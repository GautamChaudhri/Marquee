"""Read queries over the job tables: the movie a job is about, and what the Activity page
reads (the issue rule, batch counts, the summary)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.db.engine import create_session_factory
from marquee.db.models import Job, Movie
from marquee.jobs import batch, queries, queue
from marquee.jobs.registry import JobContext, JobKind

pytestmark = pytest.mark.db
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


async def _noop(ctx: JobContext) -> None:
    return None


NET = JobKind("fake_net", "network", handler=_noop)


def test_payload_movie_id() -> None:
    assert queries.payload_movie_id({"movie_id": 3, "candidate_id": 9}) == 3
    for payload in (None, {}, {"movie_id": "3"}, {"movie_id": True}, {"movie_id": 0}):
        assert queries.payload_movie_id(payload) is None


async def test_each_job_names_its_movie_in_one_query(db_engine: AsyncEngine) -> None:
    sessions = create_session_factory(db_engine)
    async with sessions() as session:
        heat = Movie(
            radarr_id=1,
            title="Heat",
            sort_title="heat",
            year=1995,
            radarr_path="/radarr/Heat (1995)",
            has_file=True,
            last_seen_at=NOW,
        )
        session.add(heat)
        await session.commit()
        jobs = [
            (await queue.enqueue(session, NET, {"movie_id": heat.id}))[0],
            (await queue.enqueue(session, NET, {"movie_id": heat.id, "candidate_id": 4}))[0],
            (await queue.enqueue(session, NET, {"movie_id": heat.id + 1000}))[0],
            (await queue.enqueue(session, NET, {}))[0],
        ]
        statements: list[str] = []

        def count(conn: object, cursor: object, statement: str, *args: object) -> None:
            statements.append(statement)

        event.listen(db_engine.sync_engine, "before_cursor_execute", count)
        try:
            found = await queries.subjects(session, jobs)
        finally:
            event.remove(db_engine.sync_engine, "before_cursor_execute", count)

    assert len(statements) == 1
    assert found == {
        jobs[0].id: queries.JobSubject(heat.id, "Heat", 1995),
        jobs[1].id: queries.JobSubject(heat.id, "Heat", 1995),
    }


# ── The Activity page ─────────────────────────────────────────────────────

SYNC = JobKind("library_sync", "network", handler=_noop)
RUN = JobKind("poster_run", "network", handler=_noop)
KNOWN = ("library_sync", "poster_run")


async def _job(
    session: object,
    kind: JobKind,
    state: str,
    finished: datetime | None = None,
    *,
    created: datetime | None = None,
    started: datetime | None = None,
    **payload: object,
) -> int:
    job, _ = await queue.enqueue(session, kind, dict(payload))  # type: ignore[arg-type]
    await session.execute(  # type: ignore[attr-defined]
        update(Job)
        .where(Job.id == job.id)
        .values(
            state=state,
            dedupe_key=None,
            finished_at=finished,
            started_at=started,
            **({"created_at": created} if created else {}),
        )
    )
    await session.commit()  # type: ignore[attr-defined]
    return job.id


def _at(hour: int, minute: int = 0, day: int = 24) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


async def _counting(session: object) -> set[int]:
    rows = await session.scalars(  # type: ignore[attr-defined]
        select(Job.id).where(queries.counts_as_issue(KNOWN))
    )
    return set(rows)


async def test_a_failure_counts_until_a_later_job_of_its_kind_succeeds(
    db_engine: AsyncEngine,
) -> None:
    async with create_session_factory(db_engine)() as session:
        old = await _job(session, SYNC, "failed", _at(1))
        await _job(session, SYNC, "succeeded", _at(2))
        new = await _job(session, SYNC, "failed", _at(3))
        assert await _counting(session) == {new}
        assert old not in await _counting(session)


async def test_a_movie_failure_needs_a_success_for_the_same_movie(db_engine: AsyncEngine) -> None:
    async with create_session_factory(db_engine)() as session:
        heat = await _job(session, RUN, "failed", _at(1), movie_id=1)
        await _job(session, RUN, "succeeded", _at(2), movie_id=2)
        assert await _counting(session) == {heat}
        await _job(session, RUN, "succeeded", _at(3), movie_id=1)
        assert await _counting(session) == set()


async def test_unknown_kinds_batches_and_dismissed_jobs_never_count(
    db_engine: AsyncEngine,
) -> None:
    async with create_session_factory(db_engine)() as session:
        await _job(session, NET, "failed", _at(1))
        parent, _ = await batch.enqueue_batch(session, [])
        await session.execute(
            update(Job).where(Job.id == parent.id).values(state="failed", finished_at=_at(1))
        )
        await session.commit()
        dismissed = await _job(session, SYNC, "failed", _at(2))
        assert await _counting(session) == {dismissed}
        await queue.dismiss(session, dismissed)
        assert await _counting(session) == set()
        # A retry clears the dismissal; failing again, it counts again.
        await queue.retry(session, dismissed)
        await session.execute(
            update(Job).where(Job.id == dismissed).values(state="failed", finished_at=_at(4))
        )
        await session.commit()
        assert await _counting(session) == {dismissed}


async def test_issue_flags_and_open_issues(db_engine: AsyncEngine) -> None:
    async with create_session_factory(db_engine)() as session:
        failed = [await _job(session, SYNC, "failed", _at(hour)) for hour in (1, 2, 3)]
        retrying = await _job(session, SYNC, "queued")
        await session.execute(update(Job).where(Job.id == retrying).values(attempt=1))
        await session.commit()
        fresh = await _job(session, SYNC, "queued")
        jobs = list(await session.scalars(select(Job).order_by(Job.id)))
        assert await queries.issue_flags(session, jobs, KNOWN) == set(failed)
        found = await queries.open_job_issues(session, 2, KNOWN)
        assert [job.id for job in found.failed] == [failed[2], failed[1]]
        assert found.failed_total == 3
        assert [job.id for job in found.retrying] == [retrying]
        assert fresh not in [job.id for job in found.retrying]


async def test_children_are_counted_by_state_in_one_query(db_engine: AsyncEngine) -> None:
    async with create_session_factory(db_engine)() as session:
        parent, children = await batch.enqueue_batch(session, [(NET, {}), (NET, {}), (NET, {})])
        await session.execute(update(Job).where(Job.id == children[0].id).values(state="running"))
        await session.execute(update(Job).where(Job.id == children[1].id).values(state="succeeded"))
        await session.commit()
        statements: list[str] = []

        def count(conn: object, cursor: object, statement: str, *args: object) -> None:
            statements.append(statement)

        event.listen(db_engine.sync_engine, "before_cursor_execute", count)
        try:
            found = await queries.children_counts(session, [parent, *children])
        finally:
            event.remove(db_engine.sync_engine, "before_cursor_execute", count)
        assert len(statements) == 1
        assert found == {parent.id: queries.ChildCounts(queued=1, running=1, succeeded=1)}
        assert found[parent.id].total == 3


async def test_the_summary_counts_local_days(db_engine: AsyncEngine) -> None:
    now = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)  # noon in Los Angeles
    async with create_session_factory(db_engine)() as session:
        # 07:30 UTC on the 18th is 23:30 on the 17th in Los Angeles.
        await _job(session, SYNC, "succeeded", created=datetime(2026, 12, 18, 7, 30, tzinfo=UTC))
        await _job(session, SYNC, "failed", created=datetime(2026, 12, 18, 9, 0, tzinfo=UTC))
        await _job(session, SYNC, "succeeded", created=datetime(2026, 11, 1, tzinfo=UTC))
        parent, _ = await batch.enqueue_batch(session, [(NET, {})])
        await session.execute(
            update(Job)
            .where(Job.job_class == "batch")
            .values(created_at=datetime(2026, 12, 18, 19, tzinfo=UTC))
        )
        await session.execute(
            update(Job)
            .where(Job.parent_id == parent.id)
            .values(created_at=datetime(2026, 12, 18, 19, tzinfo=UTC))
        )
        await session.commit()

        la = await queries.job_summary(session, "America/Los_Angeles", now)
        utc = await queries.job_summary(session, "UTC", now)

    assert len(la.days) == 14 and la.days[-1].day.isoformat() == "2026-12-18"
    assert la.days[0].day.isoformat() == "2026-12-05"
    by_day = {d.day.isoformat(): (d.jobs, d.failed) for d in la.days if d.jobs}
    # The batch's parent is left out; its child counts.
    assert by_day == {"2026-12-17": (1, 0), "2026-12-18": (2, 1)}
    assert {d.day.isoformat(): (d.jobs, d.failed) for d in utc.days if d.jobs} == {
        "2026-12-18": (3, 1)
    }
    assert (la.total, la.active, la.failed) == (4, 1, 1)
    assert (la.last_24h_jobs, la.last_24h_failed) == (3, 1)


async def test_typical_seconds_is_the_median_of_the_newest_twenty(db_engine: AsyncEngine) -> None:
    async with create_session_factory(db_engine)() as session:
        start = datetime(2026, 12, 1, tzinfo=UTC)
        for index, seconds in enumerate([100, 100, 100, 100, 100, *[10] * 20]):
            began = start + timedelta(hours=index)
            await _job(
                session,
                SYNC,
                "succeeded",
                began + timedelta(seconds=seconds),
                started=began,
            )
        for index in range(4):
            began = start + timedelta(hours=index)
            await _job(session, RUN, "succeeded", began + timedelta(seconds=5), started=began)
        found = await queries.typical_seconds(session)
    assert found == {"library_sync": 10.0}
