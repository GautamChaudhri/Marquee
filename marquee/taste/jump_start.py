"""Jump start: from no taste profile to the first one, by choosing posters in unranked runs.

A first profile needs ``TASTE_SEEDING_MIN_POSTERS`` liked posters. An installation whose
library does not hold that many posters the owner picked collects them here: while jump
start is active, Marquee keeps enough unranked runs of random movies queued or waiting for
review (:mod:`marquee.jobs.jump_start` does the queueing), every poster chosen counts, and
the profile builds by itself at the target.

One ``app_settings`` row, :data:`KEY`, holds what cannot be worked out: the state, the
owner's answer about the library's posters, when it started, and the batches it queued. No
row means it never started. It is not a setting of the Settings page, and only this module
and :mod:`marquee.jobs.jump_start` read or write it. Everything else (:class:`Status`) is
derived on each read, so it cannot go stale.
"""

from __future__ import annotations

import logging
import random
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.artwork import runs
from marquee.config import pipeline_settings
from marquee.db.models import (
    ARTWORK_POSTER,
    ORIGIN_LIBRARY,
    AppSetting,
    Artwork,
    Exemplar,
    Job,
    Movie,
    PosterRun,
)
from marquee.db.models.job import ACTIVE_STATES
from marquee.db.models.run import RUN_COMPLETED, in_product_loop
from marquee.db.models.taste import POLARITY_POSITIVE, SOURCE_SEED, STATE_ACTIVE
from marquee.library import queries
from marquee.taste import feedback, rebuild, seed

logger = logging.getLogger(__name__)

KEY = "jump_start"
# pg_advisory_xact_lock key: one change of the state, or one top-up, at a time.
LOCK = 0x4D51_2500

StateName = Literal["off", "active", "stopped", "complete"]
STATES: tuple[StateName, ...] = ("off", "active", "stopped", "complete")
Phase = Literal["collecting", "building", "ready"]
ProblemKind = Literal["runs", "library", "profile"]

SURPLUS_PERCENT = 20
"""How many more runs than posters are kept in play: some are dismissed or show nothing the
owner likes."""
BRAKE_RUNS = 5
"""This many runs in a row that failed stop the queue from replacing them."""

RUN_JOB = "poster_run"
REBUILD_JOB = "taste_rebuild"
SEED_JOB = "taste_seed"
"""The kinds of the jobs the status reads (:mod:`marquee.jobs`, which is above this package,
names them; a test holds them equal)."""

PROFILE_NOT_BUILT = "Taste profile: Not built: {reason}"
RUNS_HELD = "Runs: Not queued: Newest {count} runs failed"
LIBRARY_NOT_READ = "Library posters: Not read: {reason}"
CANCELED = "Canceled"


# ── The stored state ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class State:
    """The stored row. ``hand_picked`` is the owner's answer: the library's posters are
    hand-picked (true), or a tool's (false); none when there were none to ask about."""

    state: StateName = "off"
    hand_picked: bool | None = None
    started_at: str | None = None
    batches: tuple[int, ...] = ()

    @property
    def active(self) -> bool:
        return self.state == "active"

    def as_record(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "hand_picked": self.hand_picked,
            "started_at": self.started_at,
            "batches": list(self.batches),
        }


def parse(value: Any) -> State:
    """The state in a stored row; one this code cannot read counts as never started."""
    if value is None:
        return State()
    if not isinstance(value, Mapping) or value.get("state") not in STATES:
        logger.warning("TASTE | the stored jump start state cannot be read; ignored")
        return State()
    hand_picked, batches = value.get("hand_picked"), value.get("batches")
    return State(
        state=value["state"],
        hand_picked=hand_picked if isinstance(hand_picked, bool) else None,
        started_at=value.get("started_at"),
        batches=tuple(i for i in batches if type(i) is int) if isinstance(batches, list) else (),
    )


async def read(session: AsyncSession) -> State:
    return parse(await session.scalar(select(AppSetting.value).where(AppSetting.key == KEY)))


async def write(session: AsyncSession, state: State) -> None:
    """Store the state in the caller's transaction, which holds :func:`lock`."""
    value = state.as_record()
    await session.execute(
        insert(AppSetting)
        .values(key=KEY, value=value)
        .on_conflict_do_update(
            index_elements=[AppSetting.key], set_={"value": value, "updated_at": func.now()}
        )
    )


async def lock(session: AsyncSession) -> None:
    """Hold every other change of the state, and every other top-up, until the caller's
    transaction ends."""
    await session.execute(select(func.pg_advisory_xact_lock(LOCK)))


def now() -> str:
    return datetime.now(UTC).isoformat()


# ── The queue: how many, and which ────────────────────────────────────────


def wanted_in_play(liked: int, target: int) -> int:
    """How many movies should be waiting for a choice, or on their way there."""
    missing = max(target - liked, 0)
    return -(-missing * (100 + SURPLUS_PERCENT) // 100)


async def in_play(session: AsyncSession, being_run: Collection[int]) -> int:
    """The movies awaiting review, and those with a run queued or running (``being_run``)."""
    return await queries.count_awaiting_review(session, being_run) + len(being_run)


def _open(hand_picked: bool | None, being_run: Collection[int]) -> ColumnElement[bool]:
    """The movies the queue may take: they can be run, are not being run, have no liked
    poster, and no run of theirs ever completed. With the library's posters the
    owner's own choices, a movie that holds one is left alone too."""
    conditions = [
        runs.eligible(),
        ~exists(
            select(PosterRun.id).where(
                PosterRun.movie_id == Movie.id,
                in_product_loop(),
                PosterRun.state == RUN_COMPLETED,
            )
        ),
        ~exists(
            select(Exemplar.id).where(
                Exemplar.movie_id == Movie.id,
                Exemplar.state == STATE_ACTIVE,
                Exemplar.polarity == POLARITY_POSITIVE,
            )
        ),
    ]
    if being_run:
        conditions.append(Movie.id.not_in(list(being_run)))
    if hand_picked:
        conditions.append(
            ~exists(
                select(Artwork.id).where(
                    Artwork.movie_id == Movie.id,
                    Artwork.artwork_kind == ARTWORK_POSTER,
                    Artwork.origin == ORIGIN_LIBRARY,
                )
            )
        )
    return and_(*conditions)


async def available(
    session: AsyncSession, hand_picked: bool | None, being_run: Collection[int]
) -> int:
    """How many movies the queue may still take."""
    count = await session.scalar(
        select(func.count()).select_from(Movie).where(_open(hand_picked, being_run))
    )
    return int(count or 0)


async def draw(
    session: AsyncSession,
    count: int,
    *,
    hand_picked: bool | None,
    being_run: Collection[int],
    rng: random.Random,
) -> list[int]:
    """``count`` of those movies in the order to run them, or as many as there are: chosen
    uniformly at random, the movies never run before those whose runs all failed or were
    cancelled."""
    has_run = exists(select(PosterRun.id).where(PosterRun.movie_id == Movie.id, in_product_loop()))
    rows = await session.execute(
        select(Movie.id, has_run).where(_open(hand_picked, being_run)).order_by(Movie.id)
    )
    never_run: list[int] = []
    run_before: list[int] = []
    for movie_id, ran in rows:
        (run_before if ran else never_run).append(movie_id)
    drawn = rng.sample(never_run, min(count, len(never_run)))
    return drawn + rng.sample(run_before, min(count - len(drawn), len(run_before)))


async def runs_held(session: AsyncSession) -> bool:
    """Whether the newest runs all failed, so that replacing them would only fail again.

    It reads the jobs, not the runs: a run that no TMDB token or no processor allows fails
    before it has a record. A cancelled job says nothing either way.
    """
    newest = await session.scalars(
        select(Job.state)
        .where(Job.kind == RUN_JOB, Job.state.in_(("succeeded", "failed")))
        .order_by(Job.finished_at.desc().nulls_last(), Job.id.desc())
        .limit(BRAKE_RUNS)
    )
    states = list(newest)
    return len(states) == BRAKE_RUNS and set(states) == {"failed"}


# ── What the pages show ───────────────────────────────────────────────────


@dataclass(frozen=True)
class Problem:
    kind: ProblemKind
    text: str


@dataclass(frozen=True)
class Status:
    state: StateName
    phase: Phase | None
    """None unless the state is ``active``."""
    target: int
    liked: int
    movies: int
    available: int
    hand_picked: bool | None
    library_posters: int
    reading: bool
    """Whether the read of the library that jump start queued is queued or running: until it
    ends no runs are queued."""
    problem: Problem | None

    @property
    def locked(self) -> bool:
        """Whether Run type is held at Unranked."""
        return self.state == "active" and self.phase != "ready"


def target() -> int:
    return int(pipeline_settings.TASTE_SEEDING_MIN_POSTERS)


async def _newest(session: AsyncSession, *conditions: ColumnElement[bool]) -> Job | None:
    return await session.scalar(select(Job).where(*conditions).order_by(Job.id.desc()).limit(1))


async def _newest_read(session: AsyncSession) -> Job | None:
    """The newest read of the library that builds no profile."""
    return await _newest(
        session, Job.kind == SEED_JOB, Job.payload["build"].as_boolean().is_(False)
    )


async def phase(session: AsyncSession) -> Phase:
    """How far an active jump start is."""
    if rebuild.profile_exists():
        return "ready"
    building = await _newest(session, Job.kind == REBUILD_JOB, Job.state.in_(ACTIVE_STATES))
    return "building" if building is not None else "collecting"


async def library_was_read(session: AsyncSession) -> bool:
    """Whether the library's posters have become training posters, or were read and none of
    them could: their movies all had a liked poster."""
    if await session.scalar(select(exists().where(Exemplar.source == SOURCE_SEED))):
        return True
    newest = await _newest_read(session)
    return newest is not None and newest.state == "succeeded"


def _reason(job: Job) -> str | None:
    """Why a finished job left nothing behind, if it did not."""
    if job.state == "cancelled":
        return CANCELED
    if job.state == "failed":
        return job.error
    return (job.result or {}).get("skipped") if isinstance(job.result, dict) else None


async def _problem(
    session: AsyncSession, state: State, liked: int, open_movies: int, being_run: Collection[int]
) -> Problem | None:
    """What keeps an active jump start from going on by itself, while it is collecting."""
    if liked >= target():
        newest = await _newest(session, Job.kind == REBUILD_JOB)
        reason = _reason(newest) if newest is not None else None
        return Problem("profile", PROFILE_NOT_BUILT.format(reason=reason)) if reason else None
    if (
        open_movies
        and not being_run
        and wanted_in_play(liked, target()) > await in_play(session, being_run)
        and await runs_held(session)
    ):
        return Problem("runs", RUNS_HELD.format(count=BRAKE_RUNS))
    if state.hand_picked and not await library_was_read(session):
        newest = await _newest_read(session)
        if newest is not None and (reason := _reason(newest)):
            return Problem("library", LIBRARY_NOT_READ.format(reason=reason))
    return None


async def status(session: AsyncSession, being_run: Collection[int]) -> Status:
    """Where jump start stands. ``being_run``: the movies with a run of the product loop
    queued or running. Reads only."""
    state = await read(session)
    liked = await feedback.active_positive_count(session)
    open_movies = await available(session, state.hand_picked, being_run)
    now_in = await phase(session) if state.active else None
    movies = await session.scalar(select(func.count()).select_from(Movie).where(runs.eligible()))
    library_read = await _newest_read(session)
    return Status(
        state=state.state,
        phase=now_in,
        target=target(),
        liked=liked,
        movies=int(movies or 0),
        available=open_movies,
        hand_picked=state.hand_picked,
        library_posters=len(await seed.recorded_posters(session)),
        reading=library_read is not None and library_read.state in ACTIVE_STATES,
        problem=(
            await _problem(session, state, liked, open_movies, being_run)
            if now_in == "collecting"
            else None
        ),
    )
