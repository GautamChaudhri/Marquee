"""Jump start's jobs: starting it, keeping its runs queued, and ending it.

:mod:`marquee.taste.jump_start` holds the state and works out how many runs are wanted and of
which movies; this module changes the state and queues what follows from it, because queueing
is above the taste package.

:func:`top_up` keeps enough movies in play. It runs when jump start starts, after an answer or
an undo on any run (:mod:`marquee.jobs.review`), and when a run fails or completes, the
library read or a build of the profile ends, or a library sync succeeds (:func:`job_ended`,
called by :mod:`marquee.jobs.queue`). A cancelled run is no reason for it: whoever cancelled
the runs is not answered with new ones. Every change of the state and every top-up holds one
lock, so two at once queue once. A top-up never fails or undoes what it followed.

When the newest runs all failed, a failure queues no replacement; anything else that calls for
a top-up queues a single run, to see whether runs work again, and the first that completes
reopens the queue.
"""

from __future__ import annotations

import logging
import random
from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.models import Job, Movie
from marquee.db.models.job import FINAL_STATES
from marquee.db.models.run import RUN_RANKED, RUN_UNRANKED
from marquee.jobs import batch
from marquee.library import app_settings
from marquee.logging import PlainMessageError
from marquee.taste import feedback, jump_start, rebuild, seed

logger = logging.getLogger(__name__)

RANDOM = random.SystemRandom()
BATCH_PAYLOAD = {"scope": "jump-start"}

NOT_STARTED = "Not started: {reason}"
LIBRARY_IS_ENOUGH = (
    "{count} hand-picked library posters are enough. Build the taste profile from them."
)
ANSWER_REQUIRED = "Hand-picked: Required"
NOT_STOPPED = "Not stopped: Jump start is not active"
NOTHING_TO_STOP = "Not stopped: A taste profile exists"
NOT_BUILT = "Not saved: The taste profile is not built"
NOT_ACTIVE = "Not saved: Jump start is not active"
RUN_TYPE_LOCKED = "Run type: Locked to Unranked until jump start is complete"


class JumpStartRefusedError(PlainMessageError):
    """Jump start cannot do this now; the message says why."""


class AnswerRequiredError(PlainMessageError):
    """The library holds posters, and the owner did not say who picked them."""

    def __init__(self) -> None:
        super().__init__(ANSWER_REQUIRED)


class RunTypeLockedError(PlainMessageError):
    """Run type stays Unranked while jump start is active and no profile exists."""

    def __init__(self) -> None:
        super().__init__(RUN_TYPE_LOCKED)


async def status(session: AsyncSession) -> jump_start.Status:
    from marquee.jobs.handlers.poster_run import movies_being_run

    return await jump_start.status(session, await movies_being_run(session))


# ── Start, stop, finish ───────────────────────────────────────────────────


async def start(session: AsyncSession, hand_picked: bool | None) -> jump_start.Status:
    """Start jump start, or start it again where it stopped, and say where it stands.

    ``hand_picked``: whether the library's posters are the owner's own choices. Without an
    answer the stored one stands. Safe to repeat: it queues a library read that has not
    succeeded and tops the queue up. Only the first start is refused for the library's posters
    (they cannot be read, or are enough for a profile on their own): one that is repeated, or
    that goes on after a stop, reads them if it can and queues runs either way. Raises
    :class:`JumpStartRefusedError` and :class:`AnswerRequiredError`.
    """
    from marquee.jobs.handlers import taste_seed

    await jump_start.lock(session)
    state = await jump_start.read(session)
    answer = hand_picked if hand_picked is not None else state.hand_picked
    if not await session.scalar(select(Movie.id).limit(1)):
        raise JumpStartRefusedError(NOT_STARTED.format(reason=seed.NOT_SYNCED))
    if not await rebuild.is_first(session):
        raise JumpStartRefusedError(NOT_STARTED.format(reason=taste_seed.PROFILE_EXISTS))
    library = await taste_seed.read_preview(session)
    if answer is None and library.posters and library.refusal is None:
        raise AnswerRequiredError()
    if (
        answer
        and not await jump_start.library_was_read(session)
        and not await taste_seed.in_flight(session)
    ):
        first = state.state not in ("active", "stopped")
        reason = library.refusal
        if (
            reason is None
            and first
            and library.posters >= jump_start.target()
            and await taste_seed.seed_is_open(session)
        ):
            reason = LIBRARY_IS_ENOUGH.format(count=library.posters)
        if reason is None:
            await taste_seed.add_read(session)
        elif first:
            raise JumpStartRefusedError(NOT_STARTED.format(reason=reason))
    await jump_start.write(
        session,
        replace(
            state,
            state="active",
            hand_picked=answer,
            started_at=state.started_at if state.active else jump_start.now(),
        ),
    )
    # It commits: the answer, the read, and the run type are saved together or not at all.
    await app_settings.save(session, {"run_type": RUN_UNRANKED})
    logger.info("TASTE | jump start: active, library posters hand-picked: %s", answer)
    await top_up(session)
    return await status(session)


async def stop(session: AsyncSession) -> jump_start.Status:
    """Stop queueing runs, and cancel the queued ones and a queued read of the library. What
    is running finishes, and the runs awaiting review stay."""
    from marquee.jobs.handlers import taste_seed

    await jump_start.lock(session)
    state = await jump_start.read(session)
    if not state.active:
        raise JumpStartRefusedError(NOT_STOPPED)
    if rebuild.profile_exists():
        raise JumpStartRefusedError(NOTHING_TO_STOP)
    await jump_start.write(session, replace(state, state="stopped"))
    for batch_id in state.batches:
        await batch.cancel_batch(session, batch_id, stop_running=False)
    await taste_seed.cancel_queued_read(session)
    await session.commit()
    logger.info("TASTE | jump start: stopped")
    return await status(session)


async def finish(session: AsyncSession, run_type: str) -> jump_start.Status:
    """The profile is built: save the run type the owner chose, and end jump start."""
    await jump_start.lock(session)
    state = await jump_start.read(session)
    if not rebuild.profile_exists():
        raise JumpStartRefusedError(NOT_BUILT)
    if not state.active:
        raise JumpStartRefusedError(NOT_ACTIVE)
    await _complete(session, state)
    await app_settings.save(session, {"run_type": run_type})
    return await status(session)


async def _complete(session: AsyncSession, state: jump_start.State) -> None:
    await jump_start.write(session, replace(state, state="complete"))
    logger.info("TASTE | jump start: complete")


async def before_run_type(session: AsyncSession, run_type: str) -> None:
    """Asked before the Settings page saves Run type, in the transaction that saves it.

    While jump start is active, Ranked is refused (:class:`RunTypeLockedError`) until the
    profile exists; from then on, saving either one is the owner's choice, and ends it.
    """
    await jump_start.lock(session)
    state = await jump_start.read(session)
    if not state.active:
        return
    if rebuild.profile_exists():
        await _complete(session, state)
    elif run_type == RUN_RANKED:
        raise RunTypeLockedError()


# ── The queue ─────────────────────────────────────────────────────────────


async def job_ended(session: AsyncSession, job: Job) -> None:
    """A job's change was committed. Tops the queue up when it is one that calls for it:
    a run that completed or failed, a read of the library or a build of the profile that ended
    in any way (nothing is queued while they are in progress), and a sync that succeeded."""
    if job.state not in FINAL_STATES:
        return
    if job.kind == jump_start.RUN_JOB and job.state != "cancelled":
        await top_up(session, probe=job.state != "failed")
    elif job.kind in (jump_start.SEED_JOB, jump_start.REBUILD_JOB) or (
        job.kind == "library_sync" and job.state == "succeeded"
    ):
        await top_up(session)


async def top_up(session: AsyncSession, *, probe: bool = True) -> Job | None:
    """Queue the runs an active jump start is short of, and return their batch.

    ``session`` only says which database: the work has a session of its own, so the caller's
    objects and transaction are not touched. ``probe``: with the newest runs all failed,
    queue one run rather than none. Never raises.
    """
    try:
        async with AsyncSession(session.bind, expire_on_commit=False) as own:
            if not (await jump_start.read(own)).active:
                return None
            await own.rollback()
            return await _top_up(own, probe=probe)
    except Exception as exc:  # a boundary: what it followed is done, and stays done
        logger.warning("TASTE | jump start: no runs queued: %s: %s", type(exc).__name__, exc)
        return None


async def _top_up(session: AsyncSession, *, probe: bool) -> Job | None:
    from marquee.jobs.handlers import taste_seed
    from marquee.jobs.handlers.poster_run import enqueue_runs, movies_being_run

    await jump_start.lock(session)
    state = await jump_start.read(session)
    if not state.active or await jump_start.phase(session) != "collecting":
        return None
    if await taste_seed.in_flight(session):
        return None  # how many are missing is known when the library has been read
    being_run = await movies_being_run(session)
    liked = await feedback.active_positive_count(session)
    wanted = jump_start.wanted_in_play(liked, jump_start.target())
    short = wanted - await jump_start.in_play(session, being_run)
    if short <= 0:
        return None
    if await jump_start.runs_held(session):
        if not probe or being_run:
            return None
        short = 1
    movie_ids = await jump_start.draw(
        session, short, hand_picked=state.hand_picked, being_run=being_run, rng=RANDOM
    )
    if not movie_ids:
        return None
    parent, children = await enqueue_runs(
        session, movie_ids, payload={**BATCH_PAYLOAD, "movies": len(movie_ids)}, commit=False
    )
    await jump_start.write(session, replace(state, batches=(*state.batches, parent.id)))
    await session.commit()
    logger.info(
        "TASTE | jump start: %d runs queued (job %d); %d liked, %d in play wanted",
        len(children),
        parent.id,
        liked,
        wanted,
    )
    return parent
