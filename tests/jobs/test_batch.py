"""Batches against a real PostgreSQL server (see tests/conftest.py)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee.db.engine import create_session_factory
from marquee.db.models import Job, JobEvent
from marquee.jobs import batch, queue
from marquee.jobs.registry import CLASS_LIMITS, JobContext, JobKind

pytestmark = pytest.mark.db


async def _noop(ctx: JobContext) -> None:
    return None


NET = JobKind("fake_net", "network", handler=_noop)


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


@pytest.fixture
async def session(sessions: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with sessions() as session:
        yield session


async def _job(session: AsyncSession, job_id: int) -> Job:
    job = await session.scalar(
        select(Job).where(Job.id == job_id), execution_options={"populate_existing": True}
    )
    assert job is not None
    await session.commit()
    return job


async def _events(session: AsyncSession, job_id: int) -> list[str]:
    rows = await session.scalars(
        select(JobEvent.type).where(JobEvent.job_id == job_id).order_by(JobEvent.id)
    )
    return list(rows)


async def _batch(session: AsyncSession, size: int) -> tuple[Job, list[Job]]:
    return await batch.enqueue_batch(
        session, [(NET, {"n": n}) for n in range(size)], payload={"label": "test"}
    )


async def _claim_all(session: AsyncSession) -> list[int]:
    claimed = []
    while (job := await queue.claim(session, list(CLASS_LIMITS))) is not None:
        claimed.append(job.id)
    return claimed


async def test_a_batch_is_a_running_parent_with_queued_children(session: AsyncSession) -> None:
    parent, children = await _batch(session, 3)

    assert (parent.kind, parent.job_class, parent.state) == ("batch", "batch", "running")
    assert parent.payload == {"label": "test"}
    assert [c.payload for c in children] == [{"n": 0}, {"n": 1}, {"n": 2}]
    assert {(c.state, c.parent_id) for c in children} == {("queued", parent.id)}
    assert await _events(session, parent.id) == ["queued"]
    # The worker never runs the parent itself.
    assert sorted(await _claim_all(session)) == sorted(c.id for c in children)


async def test_the_last_child_to_succeed_finishes_the_batch(session: AsyncSession) -> None:
    parent, children = await _batch(session, 2)
    await _claim_all(session)

    await queue.succeed(session, children[0].id, None)
    assert (await _job(session, parent.id)).state == "running"
    await queue.succeed(session, children[1].id, None)

    done = await _job(session, parent.id)
    assert done.state == "succeeded"
    assert done.result == {"total": 2, "succeeded": 2, "failed": 0, "cancelled": 0}
    assert done.finished_at is not None
    assert await _events(session, parent.id) == ["queued", "succeeded"]


async def test_a_failed_child_fails_the_batch(session: AsyncSession) -> None:
    parent, children = await _batch(session, 2)
    await _claim_all(session)

    await queue.fail(session, children[0].id, "boom")
    await queue.succeed(session, children[1].id, None)

    done = await _job(session, parent.id)
    assert done.state == "failed"
    assert done.result == {"total": 2, "succeeded": 1, "failed": 1, "cancelled": 0}


async def test_a_child_waiting_for_a_retry_keeps_the_batch_open(session: AsyncSession) -> None:
    kind = JobKind("fake_retry", "network", handler=_noop, max_attempts=2)
    parent, (child,) = await batch.enqueue_batch(session, [(kind, {})])
    await _claim_all(session)

    assert await queue.fail(session, child.id, "boom") == "queued"

    assert (await _job(session, parent.id)).state == "running"


async def test_cancelling_a_batch(session: AsyncSession) -> None:
    parent, children = await _batch(session, 3)
    running = await queue.claim(session, ["network"])
    assert running is not None

    asked = await queue.request_cancel(session, parent.id)

    assert (asked.state, asked.cancel_requested) == ("running", True)
    states = {c.id: (await _job(session, c.id)) for c in children}
    assert states[running.id].state == "running" and states[running.id].cancel_requested
    assert {j.state for i, j in states.items() if i != running.id} == {"cancelled"}

    await queue.mark_cancelled(session, running.id, "stopped")

    done = await _job(session, parent.id)
    assert done.state == "cancelled"
    assert done.result == {"total": 3, "succeeded": 0, "failed": 0, "cancelled": 3}
    assert await _events(session, parent.id) == ["queued", "cancel_requested", "cancelled"]
    assert await _events(session, running.id) == [
        "queued",
        "started",
        "cancel_requested",
        "cancelled",
    ]


async def test_a_batch_can_be_cancelled_without_stopping_what_runs(session: AsyncSession) -> None:
    parent, children = await _batch(session, 3)
    running = await queue.claim(session, ["network"])
    assert running is not None

    job = await batch.cancel_batch(session, parent.id, stop_running=False)
    await session.commit()

    assert job is not None and (job.state, job.cancel_requested) == ("running", True)
    states = {c.id: (await _job(session, c.id)) for c in children}
    assert (states[running.id].state, states[running.id].cancel_requested) == ("running", False)
    assert {j.state for i, j in states.items() if i != running.id} == {"cancelled"}

    # It finishes, and the batch ends as cancelled, not as failed.
    assert await queue.succeed(session, running.id, {})
    done = await _job(session, parent.id)
    assert done.state == "cancelled"
    assert done.result == {"total": 3, "succeeded": 1, "failed": 0, "cancelled": 2}


async def test_cancelling_it_again_reaches_what_was_left_running(session: AsyncSession) -> None:
    parent, _ = await _batch(session, 3)
    running = await queue.claim(session, ["network"])
    assert running is not None
    await batch.cancel_batch(session, parent.id, stop_running=False)
    await session.commit()

    again = await queue.request_cancel(session, parent.id)

    assert (again.id, again.state) == (parent.id, "running")
    assert (await _job(session, running.id)).cancel_requested
    # A third time there is nothing left to ask, and nothing more is written down.
    await queue.request_cancel(session, parent.id)
    assert await _events(session, running.id) == ["queued", "started", "cancel_requested"]
    assert await _events(session, parent.id) == ["queued", "cancel_requested"]


async def test_cancelling_it_again_reaches_a_child_queued_for_another_attempt(
    session: AsyncSession,
) -> None:
    kind = JobKind("fake_retry", "network", handler=_noop, max_attempts=2)
    parent, _ = await batch.enqueue_batch(session, [(kind, {})])
    running = await queue.claim(session, ["network"])
    assert running is not None
    await batch.cancel_batch(session, parent.id, stop_running=False)
    await session.commit()
    assert await queue.fail(session, running.id, "The share did not answer") == "queued"

    assert (await queue.request_cancel(session, parent.id)).state == "cancelled"
    assert (await _job(session, running.id)).state == "cancelled"


async def test_cancelling_a_batch_of_queued_children_finishes_it_at_once(
    session: AsyncSession,
) -> None:
    parent, _ = await _batch(session, 2)

    cancelled = await queue.request_cancel(session, parent.id)

    assert cancelled.state == "cancelled"
    assert cancelled.result == {"total": 2, "succeeded": 0, "failed": 0, "cancelled": 2}
    with pytest.raises(queue.JobStateError, match="Canceled. Only"):
        await queue.request_cancel(session, parent.id)


async def test_an_empty_batch_is_done_at_once(session: AsyncSession) -> None:
    parent, children = await batch.enqueue_batch(session, [])

    assert children == []
    done = await _job(session, parent.id)
    assert (done.state, done.result["total"]) == ("succeeded", 0)


async def test_a_batch_cannot_be_retried_and_is_never_an_orphan(session: AsyncSession) -> None:
    parent, children = await _batch(session, 1)

    assert await queue.recover_orphans(session) == []
    assert (await _job(session, parent.id)).state == "running"
    await queue.request_cancel(session, parent.id)
    with pytest.raises(queue.JobStateError):
        await queue.retry(session, parent.id)


async def test_an_orphaned_child_that_fails_finishes_its_batch(session: AsyncSession) -> None:
    parent, _ = await _batch(session, 1)
    await _claim_all(session)

    (orphan,) = await queue.recover_orphans(session)

    assert orphan.state == "failed"
    assert (await _job(session, parent.id)).state == "failed"


async def test_children_finishing_at_once_still_finish_their_batch(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as setup:
        batches = [await _batch(setup, 2) for _ in range(10)]
        await _claim_all(setup)

    async def finish(job_id: int) -> None:
        async with sessions() as session:
            await queue.succeed(session, job_id, None)

    await asyncio.gather(*(finish(c.id) for _, children in batches for c in children))

    async with sessions() as check:
        for parent, _ in batches:
            done = await _job(check, parent.id)
            assert done.state == "succeeded", done.id
            assert await _events(check, parent.id) == ["queued", "succeeded"]


PER_MOVIE = JobKind("fake_per_movie", "network", handler=_noop, dedupe_key="movie:{movie_id}")


async def test_a_child_keeps_its_dedupe_key_and_a_taken_key_is_left_out(
    session: AsyncSession,
) -> None:
    active, _ = await queue.enqueue(session, PER_MOVIE, {"movie_id": 2})

    parent, children = await batch.enqueue_batch(
        session,
        [(PER_MOVIE, {"movie_id": m}) for m in (1, 2, 3, 3)],
        payload={"scope": "test"},
    )

    assert [c.payload["movie_id"] for c in children] == [1, 3]
    assert [c.dedupe_key for c in children] == ["movie:1", "movie:3"]
    assert all(c.parent_id == parent.id for c in children)
    queued = await session.scalar(
        select(JobEvent.data).where(JobEvent.job_id == parent.id, JobEvent.type == "queued")
    )
    assert queued == {"children": 2, "skipped": 2}
    # The job that held the key is untouched and still alone under it.
    assert (await _job(session, active.id)).parent_id is None


async def test_a_batch_whose_children_are_all_taken_is_done_at_once(
    session: AsyncSession,
) -> None:
    await queue.enqueue(session, PER_MOVIE, {"movie_id": 5})

    parent, children = await batch.enqueue_batch(session, [(PER_MOVIE, {"movie_id": 5})])

    assert children == []
    assert (await _job(session, parent.id)).state == "succeeded"


# ── A finished batch whose child is retried ───────────────────────────────


async def _finish(session: AsyncSession, job_id: int, how: str) -> None:
    """Claim the job (it is queued) and end it: succeed or fail."""
    claimed = await queue.claim(session, list(CLASS_LIMITS))
    assert claimed is not None and claimed.id == job_id
    if how == "succeed":
        await queue.succeed(session, job_id, None)
    else:
        await queue.fail(session, job_id, "boom again")


@pytest.fixture
def announced(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real = batch.notifications.on_batch_finished

    async def counted(session: AsyncSession, parent_id: int) -> None:
        calls.append(parent_id)
        await real(session, parent_id)

    monkeypatch.setattr(batch.notifications, "on_batch_finished", counted)
    return calls


async def test_a_retried_child_that_succeeds_makes_a_failed_batch_succeed(
    session: AsyncSession, announced: list[int]
) -> None:
    parent, children = await _batch(session, 2)
    await _claim_all(session)
    await queue.fail(session, children[0].id, "boom")
    await queue.succeed(session, children[1].id, None)
    failed = await _job(session, parent.id)
    assert failed.state == "failed" and announced == [parent.id]

    await queue.retry(session, children[0].id)
    # While the child waits and runs, the batch stays as it finished; it is never claimed.
    waiting = await _job(session, parent.id)
    assert (waiting.state, waiting.finished_at) == ("failed", failed.finished_at)
    await _finish(session, children[0].id, "succeed")

    done = await _job(session, parent.id)
    assert done.state == "succeeded"
    assert done.result == {"total": 2, "succeeded": 2, "failed": 0, "cancelled": 0}
    assert (done.started_at, done.finished_at) == (failed.started_at, failed.finished_at)
    assert await _events(session, parent.id) == ["queued", "failed", "succeeded"]
    # Nothing is announced twice.
    assert announced == [parent.id]


async def test_one_of_two_failed_children_retried_leaves_it_failed_with_new_counts(
    session: AsyncSession,
) -> None:
    parent, children = await _batch(session, 3)
    await _claim_all(session)
    await queue.fail(session, children[0].id, "boom")
    await queue.fail(session, children[1].id, "boom")
    await queue.succeed(session, children[2].id, None)

    await queue.retry(session, children[0].id)
    await _finish(session, children[0].id, "succeed")

    done = await _job(session, parent.id)
    assert done.state == "failed"
    assert done.result == {"total": 3, "succeeded": 2, "failed": 1, "cancelled": 0}
    assert await _events(session, parent.id) == ["queued", "failed", "failed"]


async def test_a_retried_child_that_fails_again_changes_nothing(session: AsyncSession) -> None:
    parent, children = await _batch(session, 2)
    await _claim_all(session)
    await queue.fail(session, children[0].id, "boom")
    await queue.succeed(session, children[1].id, None)
    before = await _job(session, parent.id)

    await queue.retry(session, children[0].id)
    await _finish(session, children[0].id, "fail")

    after = await _job(session, parent.id)
    assert (after.state, after.result, after.finished_at) == (
        before.state,
        before.result,
        before.finished_at,
    )
    # No event says something changed when nothing did.
    assert await _events(session, parent.id) == ["queued", "failed"]


async def test_a_cancelled_batch_whose_children_all_succeed_on_retry_succeeds(
    session: AsyncSession,
) -> None:
    parent, children = await _batch(session, 2)
    await queue.request_cancel(session, parent.id)
    cancelled = await _job(session, parent.id)
    assert cancelled.state == "cancelled" and cancelled.cancel_requested

    await queue.retry(session, children[0].id)
    await _finish(session, children[0].id, "succeed")
    # One child still cancelled: still cancelled, with the counts as they are now.
    middle = await _job(session, parent.id)
    assert middle.state == "cancelled"
    assert middle.result == {"total": 2, "succeeded": 1, "failed": 0, "cancelled": 1}

    await queue.retry(session, children[1].id)
    await _finish(session, children[1].id, "succeed")
    done = await _job(session, parent.id)
    assert done.state == "succeeded"
    assert done.result == {"total": 2, "succeeded": 2, "failed": 0, "cancelled": 0}
    assert await _events(session, parent.id) == [
        "queued",
        "cancel_requested",
        "cancelled",
        "cancelled",
        "succeeded",
    ]


async def test_two_retried_children_settle_the_batch_once_both_end(session: AsyncSession) -> None:
    parent, children = await _batch(session, 2)
    await _claim_all(session)
    await queue.fail(session, children[0].id, "boom")
    await queue.fail(session, children[1].id, "boom")

    await queue.retry(session, children[0].id)
    await queue.retry(session, children[1].id)
    await _finish(session, children[0].id, "succeed")
    # The other is still queued: the batch waits.
    assert (await _job(session, parent.id)).state == "failed"
    await _finish(session, children[1].id, "succeed")
    assert (await _job(session, parent.id)).state == "succeeded"
    assert await _events(session, parent.id) == ["queued", "failed", "succeeded"]


async def test_a_running_batch_with_a_cancel_asked_still_ends_cancelled(
    session: AsyncSession,
) -> None:
    """The rule for a batch still running is as before: a cancel asked for wins."""
    parent, children = await _batch(session, 1)
    await _claim_all(session)
    await queue.request_cancel(session, parent.id)
    await queue.succeed(session, children[0].id, None)
    done = await _job(session, parent.id)
    assert done.state == "cancelled"
    assert done.result == {"total": 1, "succeeded": 1, "failed": 0, "cancelled": 0}
