"""Review: the owner's feedback, with the deploy and the rebuild it calls for, in one commit.

:func:`submit` records the feedback (:func:`marquee.taste.feedback.record`), queues the
owner's deploy of the chosen candidate when the action deploys and the caller did not say
otherwise, queues a ``taste_rebuild`` when the exemplar revision changed and the build could
make a profile (:func:`marquee.taste.rebuild.could_publish`: a first profile needs the
minimum of liked posters), and commits once. :func:`revoke` and :func:`remove` likewise, with
no deploy. The API and the command line call these; the taste package cannot, because
queueing a job is above it.

While an installation that never had a taste profile has its library's posters read (a
``taste_seed`` job queued or running), every answer but a ``dismiss`` and its undo is refused
and nothing is recorded: the seed's import was made for an installation with no training
poster yet.

A choice whose poster cannot be written, because the movie's folder is read-only or closed to
Marquee, is refused before anything is recorded. A refused deploy (the movie has no folder to write to) does not undo the feedback: the
exemplars are the owner's statement, the deploy is a separate matter. The result says why.

Once an answer is committed, the movie's older runs of the product loop go, rows, candidates,
and folders (:func:`marquee.artwork.runs.remove_superseded`): an answered movie keeps one
run. That never fails or undoes the answer; what it cannot delete now, retention's ``runs``
rule deletes later. An active jump start then queues what the answer left short
(:func:`marquee.jobs.jump_start.top_up`), which never fails it either.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.artwork import runs
from marquee.db.models import Job, Movie, PosterRun, PreferenceEvent
from marquee.db.models.taste import ACTION_DISMISS, ACTION_REMOVE
from marquee.jobs import jump_start
from marquee.jobs.handlers import taste_seed
from marquee.jobs.handlers.poster_write import (
    WriteRefusedError,
    add_deploy,
    cancel_undone,
    folder_refusal,
)
from marquee.jobs.handlers.taste_rebuild import TASTE_REBUILD, add_rebuild
from marquee.taste import exemplars, feedback, rebuild

logger = logging.getLogger(__name__)

LIBRARY_BEING_READ = "Not recorded: Library posters are being read"


@dataclass
class ReviewResult:
    outcome: feedback.Outcome
    deploy_job: Job | None = None
    deploy_note: str | None = None
    rebuild_job: Job | None = None
    rebuild_note: str | None = None
    """Why the changed training posters queued no rebuild."""

    @property
    def created(self) -> bool:
        """False when the idempotency key was used before and nothing changed now."""
        return not self.outcome.replayed


async def _jobs_of(session: AsyncSession, event_id: int) -> tuple[Job | None, Job | None]:
    """The deploy and the rebuild that the event queued, found by the event id they carry."""
    rows = await session.scalars(
        select(Job).where(Job.payload["event_id"].as_integer() == event_id).order_by(Job.id)
    )
    jobs = list(rows)
    deploy = next((job for job in jobs if job.kind == "poster_deploy"), None)
    rebuild = next((job for job in jobs if job.kind == TASTE_REBUILD.name), None)
    return deploy, rebuild


async def _replayed(session: AsyncSession, outcome: feedback.Outcome) -> ReviewResult:
    deploy, rebuild = await _jobs_of(session, outcome.event.id)
    await session.commit()
    return ReviewResult(outcome=outcome, deploy_job=deploy, rebuild_job=rebuild)


async def _refuse_during_library_read(
    session: AsyncSession, action: str | None, *, undoes: int | None = None
) -> None:
    """Refuse an answer that changes the training posters while the library's are read for
    the first profile. ``undoes``: the event an undo takes back.

    Asked twice: before anything is done, because a refusal takes back what was recorded and
    not what was done to files, and last, when a read queued meanwhile is seen.
    """
    if undoes is not None:
        undone = await session.get(PreferenceEvent, undoes)
        action = undone.action if undone is not None else None
    if action == ACTION_DISMISS or not await rebuild.is_first(session):
        return
    if await taste_seed.in_flight(session):
        raise feedback.FeedbackRefusedError(LIBRARY_BEING_READ)


async def _refuse_first(
    session: AsyncSession, idempotency_key: str, action: str | None, *, undoes: int | None = None
) -> None:
    """:func:`_refuse_during_library_read` before anything is done. A key already used is a
    replay, which changes nothing and is answered."""
    if await feedback.event_by_key(session, idempotency_key) is None:
        await _refuse_during_library_read(session, action, undoes=undoes)


async def _queue(session: AsyncSession, outcome: feedback.Outcome, *, deploy: bool) -> ReviewResult:
    result = ReviewResult(outcome=outcome)
    if deploy and outcome.deploy_candidate_id is not None:
        try:
            result.deploy_job, _ = await add_deploy(
                session, outcome.deploy_candidate_id, event_id=outcome.event.id
            )
        except WriteRefusedError as exc:
            result.deploy_note = str(exc)
    if outcome.revision_changed:
        assert outcome.revision_after is not None
        await rebuild.lock_first_profile(session)
        liked = await feedback.active_positive_count(session)
        if await rebuild.could_publish(session, liked):
            # Counted again under the lock: another answer may have changed the set since.
            result.rebuild_job, _ = await add_rebuild(
                session, await exemplars.revision(session), event_id=outcome.event.id
            )
        else:
            result.rebuild_note = rebuild.too_few_liked(liked)
    # Last: the wait for another answer's lock is behind it, and only the commit follows.
    await _refuse_during_library_read(
        session, outcome.event.action, undoes=outcome.event.revokes_event_id
    )
    return result


async def _remove_superseded(session: AsyncSession, movie_id: int) -> None:
    """Delete the runs the answer replaced; a failure is logged and left for retention."""
    try:
        await runs.remove_superseded(session, movie_id)
    except Exception as exc:
        await session.rollback()
        logger.warning(
            "REVIEW | movie %d: older runs stay for retention: %s: %s",
            movie_id,
            type(exc).__name__,
            exc,
        )


async def _refuse_unwritable(
    session: AsyncSession, run_id: int, action: str, idempotency_key: str
) -> None:
    """Refuse a choice whose poster cannot be written in the movie's folder, before anything
    is recorded: the run stays in the review list and can be answered once the folder is
    mended. A key already used is a replay, which queues nothing."""
    if action not in feedback.DEPLOYING:
        return
    if await feedback.event_by_key(session, idempotency_key) is not None:
        return
    run = await session.get(PosterRun, run_id)
    movie = await session.get(Movie, run.movie_id) if run is not None else None
    if movie is None or not movie.is_present or not movie.has_file:
        return
    if (refusal := await folder_refusal(session, movie)) is not None:
        raise feedback.FeedbackRefusedError(refusal)


async def submit(
    session: AsyncSession,
    *,
    run_id: int,
    action: str,
    idempotency_key: str,
    candidate_id: int | None = None,
    order: list[int] | None = None,
    hated: list[int] | None = None,
    shown: list[int] | None = None,
    deploy: bool = True,
) -> ReviewResult:
    """Record feedback on a run, queue what it calls for, and commit once."""
    try:
        await _refuse_first(session, idempotency_key, action)
        if deploy:
            await _refuse_unwritable(session, run_id, action, idempotency_key)
        outcome = await feedback.record(
            session,
            run_id=run_id,
            action=action,
            idempotency_key=idempotency_key,
            candidate_id=candidate_id,
            order=order,
            hated=hated,
            shown=shown,
        )
        movie_id = outcome.event.movie_id
        if outcome.replayed:
            result = await _replayed(session, outcome)
        else:
            result = await _queue(session, outcome, deploy=deploy)
            await session.commit()
    except IntegrityError:
        # The same key, sent twice at once: the other request recorded it first.
        await session.rollback()
        existing = await feedback.event_by_key(session, idempotency_key)
        if existing is None:
            raise
        return await _replayed(session, await feedback.replay(session, existing))
    except BaseException:
        await session.rollback()
        raise
    await _remove_superseded(session, movie_id)
    await jump_start.top_up(session)
    return result


async def revoke(
    session: AsyncSession, *, event_id: int, idempotency_key: str | None = None
) -> ReviewResult:
    """Revoke one earlier event, cancel its poster write if that has not happened yet, queue
    the rebuild the revoke calls for, and commit once."""
    try:
        key = idempotency_key or feedback.revoke_key(event_id)
        await _refuse_first(session, key, None, undoes=event_id)
        outcome = await feedback.revoke(session, event_id=event_id, idempotency_key=idempotency_key)
        if outcome.replayed:
            return await _replayed(session, outcome)
        await cancel_undone(session, outcome.event.movie_id, event_id)
        result = await _queue(session, outcome, deploy=False)
        await session.commit()
    except BaseException:
        await session.rollback()
        raise
    await jump_start.top_up(session)
    return result


async def remove(session: AsyncSession, *, exemplar_id: int, idempotency_key: str) -> ReviewResult:
    """Stop learning from one exemplar, queue the rebuild it calls for, and commit once."""
    try:
        await _refuse_first(session, idempotency_key, ACTION_REMOVE)
        outcome = await feedback.remove(
            session, exemplar_id=exemplar_id, idempotency_key=idempotency_key
        )
        if outcome.replayed:
            return await _replayed(session, outcome)
        result = await _queue(session, outcome, deploy=False)
        await session.commit()
    except IntegrityError:
        # The same key, sent twice at once: the other request recorded it first.
        await session.rollback()
        existing = await feedback.event_by_key(session, idempotency_key)
        if existing is None:
            raise
        return await _replayed(session, await feedback.replay(session, existing))
    except BaseException:
        await session.rollback()
        raise
    await jump_start.top_up(session)
    return result
