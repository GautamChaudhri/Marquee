"""Batches: a parent row grouping child jobs, finished by its last child.

The worker never runs a parent. It is ``running`` from the moment it is queued, and the
transaction that moves its last active child to a final state also finishes it: succeeded
if every child did, cancelled if a cancel was asked for, otherwise failed, with the counts
in its ``result``. The parent's row is locked before its children are counted, so two
children finishing at once cannot each see the other still running.

A child keeps its kind's dedupe key: a child whose key already has an active job (or that
repeats another child's key) is left out, and the parent's ``queued`` event counts it as
skipped.

A child retried after its batch has finished does not reopen it: the batch stays finished
while the child is queued or running, is never claimed, and keeps its ``started_at`` and
``finished_at`` (its duration is the first pass's). When the retried child reaches a final
state, in that same transaction, the batch's state and counts are worked out again from its
children, once none of them is active: succeeded when every child succeeded (even if a
cancel was once asked for), otherwise cancelled when a cancel was asked for, else failed.
Only a change is written, as one event with the new counts; nothing is announced again.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.models import Job, JobEvent
from marquee.db.models.job import ACTIVE_STATES
from marquee.jobs.registry import BATCH, JobKind
from marquee.jobs.store import FRESH, add_event, check_json, notify
from marquee.library import notifications

# The dedupe index's predicate, written out. As bound values it fails: an expanding IN
# cannot be used with executemany, and once the server plans a prepared statement
# without its values it can no longer match them to the partial index.
ACTIVE = text(f"state IN ({', '.join(repr(state) for state in ACTIVE_STATES)})")


async def enqueue_batch(
    session: AsyncSession,
    children: Sequence[tuple[JobKind, dict[str, Any]]],
    *,
    payload: dict[str, Any] | None = None,
    priority: int = 0,
    commit: bool = True,
) -> tuple[Job, list[Job]]:
    """Queue a parent and its children in one transaction.

    Returns the parent and the children actually queued: one whose dedupe key is taken is
    left out, and with none left the parent has already succeeded. With ``commit`` false the caller commits, so rows of its own can join the
    same transaction.
    """
    payload = payload or {}
    for value in (payload, *(child for _, child in children)):
        check_json(value, "payload")
    rows: list[dict[str, Any]] = []
    keys: set[str] = set()
    for kind, child_payload in children:
        key = kind.dedupe_key_for(child_payload)
        if key is not None:
            if key in keys:
                continue
            keys.add(key)
        rows.append(
            {
                "kind": kind.name,
                "job_class": kind.job_class,
                "state": "queued",
                "payload": child_payload,
                "priority": priority,
                "max_attempts": kind.max_attempts,
                "dedupe_key": key,
            }
        )
    parent = await session.scalar(
        insert(Job)
        .values(
            kind=BATCH,
            job_class=BATCH,
            state="running",
            payload=payload,
            priority=priority,
            started_at=func.now(),
        )
        .returning(Job),
        execution_options=FRESH,
    )
    assert parent is not None
    jobs: list[Job] = []
    if rows:
        statement = (
            pg_insert(Job)
            .on_conflict_do_nothing(index_elements=[Job.dedupe_key], index_where=ACTIVE)
            .returning(Job)
        )
        inserted = await session.scalars(
            statement, [{**row, "parent_id": parent.id} for row in rows]
        )
        jobs = sorted(inserted, key=lambda job: job.id)
    await add_event(
        session,
        parent.id,
        "queued",
        data={"children": len(jobs), "skipped": len(children) - len(jobs)},
    )
    if jobs:
        await session.execute(
            insert(JobEvent),
            [
                {"job_id": job.id, "type": "queued", "data": {"parent_id": parent.id}}
                for job in jobs
            ],
        )
    # A batch with nothing to do is done at once. Its row then changed in the database, so it
    # is read again: the caller's copy would otherwise be loaded outside a query, and fail.
    if await finish_parent_if_done(session, parent.id) is not None:
        await session.refresh(parent)
    await notify(session, f"new {parent.id}")
    if commit:
        await session.commit()
    return parent, jobs


async def _child_counts(session: AsyncSession, parent_id: int) -> Any:
    return (
        await session.execute(
            select(
                func.count().label("total"),
                func.count().filter(Job.state == "succeeded").label("succeeded"),
                func.count().filter(Job.state == "failed").label("failed"),
                func.count().filter(Job.state == "cancelled").label("cancelled"),
                func.count().filter(Job.state.in_(ACTIVE_STATES)).label("active"),
            ).where(Job.parent_id == parent_id)
        )
    ).one()


def _outcome(counts: Any, cancel_requested: bool) -> tuple[str, dict[str, int]]:
    """A finished batch's state and result from its children's counts."""
    result = {
        "total": counts.total,
        "succeeded": counts.succeeded,
        "failed": counts.failed,
        "cancelled": counts.cancelled,
    }
    if counts.succeeded == counts.total:
        return "succeeded", result
    return ("cancelled" if cancel_requested else "failed"), result


async def finish_parent_if_done(session: AsyncSession, parent_id: int) -> str | None:
    """Finish the parent if no child is still active; returns its final state, if any.

    A parent that had already finished (a retried child ended) has its state and counts
    worked out again instead; it returns its state only when they changed. Runs inside the
    transaction that finished a child, and does not commit.
    """
    parent = (
        await session.execute(
            select(Job.state, Job.cancel_requested, Job.result)
            .where(Job.id == parent_id, Job.job_class == BATCH)
            .with_for_update()
        )
    ).one_or_none()
    if parent is None:
        return None
    if parent.state != "running":
        return await _settle_again(session, parent_id, parent)
    counts = await _child_counts(session, parent_id)
    if counts.active:
        return None
    if parent.cancel_requested:
        state, result = "cancelled", _outcome(counts, True)[1]
    else:
        state, result = _outcome(counts, False)
    await session.execute(
        update(Job)
        .where(Job.id == parent_id, Job.state == "running")
        .values(state=state, result=result, finished_at=func.now())
    )
    await add_event(session, parent_id, state, data=result)
    await notifications.on_batch_finished(session, parent_id)
    return state


async def _settle_again(session: AsyncSession, parent_id: int, parent: Any) -> str | None:
    """A finished batch whose child ended again: its state and counts from its children, as
    they are now. It stays as it is while a child is still active, and writes nothing (no
    event, no notification) when nothing changed. ``finished_at`` does not move."""
    counts = await _child_counts(session, parent_id)
    if counts.active:
        return None
    state, result = _outcome(counts, bool(parent.cancel_requested))
    if state == parent.state and result == parent.result:
        return None
    await session.execute(
        update(Job).where(Job.id == parent_id).values(state=state, result=result),
        execution_options={"synchronize_session": False},
    )
    await add_event(session, parent_id, state, message="Updated after a retry", data=result)
    return state


async def cancel_batch(
    session: AsyncSession, parent_id: int, *, stop_running: bool = True
) -> Job | None:
    """Cancel a running batch: its queued children now, its running ones on request. With
    ``stop_running`` false the running ones are not asked: they finish, and the batch then
    ends as cancelled. Asking again reaches the children an earlier request left running, or
    that were queued again since; with none, it changes nothing.

    Returns the parent, or ``None`` when ``parent_id`` is not a running batch. Does not
    commit.
    """
    running = (Job.id == parent_id, Job.job_class == BATCH, Job.state == "running")
    parent = await session.scalar(
        update(Job)
        .where(*running, Job.cancel_requested.is_(False))
        .values(cancel_requested=True)
        .returning(Job),
        execution_options=FRESH,
    )
    if parent is not None:
        await add_event(session, parent_id, "cancel_requested")
    elif await session.scalar(select(Job.id).where(*running).with_for_update()) is None:
        return None
    cancelled = (
        await session.scalars(
            update(Job)
            .where(Job.parent_id == parent_id, Job.state == "queued")
            .values(state="cancelled", cancel_requested=True, finished_at=func.now())
            .returning(Job.id)
        )
    ).all()
    asked: Sequence[int] = ()
    if stop_running:
        asked = (
            await session.scalars(
                update(Job)
                .where(
                    Job.parent_id == parent_id,
                    Job.state == "running",
                    Job.cancel_requested.is_(False),
                )
                .values(cancel_requested=True)
                .returning(Job.id)
            )
        ).all()
    events = [
        {"job_id": job_id, "type": "cancelled", "message": "Batch canceled"} for job_id in cancelled
    ] + [{"job_id": job_id, "type": "cancel_requested"} for job_id in asked]
    if events:
        await session.execute(insert(JobEvent), events)
    if asked:
        await notify(session, f"cancel {parent_id}")
    await finish_parent_if_done(session, parent_id)
    return await session.scalar(select(Job).where(Job.id == parent_id), execution_options=FRESH)
