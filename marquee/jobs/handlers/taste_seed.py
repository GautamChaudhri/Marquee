"""The ``taste_seed`` job: build the first taste profile, as ``marquee taste seed`` followed
by ``marquee taste import-seed`` do.

Setup queues it once the first sync is done. The handler runs in the worker:

1. It refuses as the command does. Once exemplar records exist the profile is built from
   them (:func:`marquee.taste.seed.exemplar_refusal`), unless they are this job's own
   import, finished by an earlier attempt: then there is nothing left to do.
2. A staged set already on disk is built from as it is, as ``taste seed --reuse`` does: it
   is the record of the owner's picks, and an earlier attempt of this job may have written
   it. The job never scans again over a staged set (that is ``--rescan``, a command-line
   decision). Otherwise it reads the library from the database
   (:func:`marquee.taste.seed.load_library`); a library Marquee has written to is not
   scanned (:func:`marquee.taste.seed.library_written`).
3. The GPU child, the one process that decodes images, plans and stages with the command's
   own code, reporting each recorded poster it reads, and builds the profile with the
   trainer exactly as the command does (:func:`marquee.jobs.handlers.gpu.taste_seed`).
4. :func:`marquee.taste.seed.import_seed` makes the staged set the first exemplar records and
   registers the profile.

Every step is safe to repeat, so a second attempt (or a second job) finishes what the first
began. Nothing here changes what the seed decides.

**The read without a build** (:data:`READ_ONLY`) is the same job for the jump start, when the
owner chose the library's posters by hand and there are too few of them for a profile: they
are staged by the same code and become training posters
(:func:`marquee.taste.seed.import_posters`), and no profile is built or registered. It runs
while there has never been a profile, training posters the owner chose meanwhile or not. When
those and the library's reach the minimum together, it queues the first build itself.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.cancellation import JobCancelledError
from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import Exemplar, Job, Movie
from marquee.db.models.job import ACTIVE_STATES
from marquee.fs.paths import PathMappingError
from marquee.jobs import queue
from marquee.jobs.gpu_child import describe_error
from marquee.jobs.handlers.taste_rebuild import FIRST_PROFILE_PRIORITY, add_rebuild
from marquee.jobs.registry import JobContext, JobKind, PermanentJobError
from marquee.library import app_settings, engine_settings, library_folders
from marquee.ml.model_manifest import PUT_BACK
from marquee.taste import exemplars, feedback, jump_start, rebuild, seed

logger = logging.getLogger(__name__)

KIND = "taste_seed"
NOT_SYNCED = "Library not synced yet"
CHILD_FUNCTION = "marquee.jobs.handlers.gpu:taste_seed"
READ_FUNCTION = "marquee.jobs.handlers.gpu:library_read"
READ_ONLY = {"build": False}
"""The payload of a read of the library that builds no profile."""
PROFILE_EXISTS = "A taste profile exists"
NOT_IMPORTED = "The library posters could not be saved. Problems: {count} (listed in the log)"
POSTERS_READ = "Library posters read: {count}"


def missing_models(missing: list[str]) -> str:
    return f"Model files missing: {', '.join(missing)}. {PUT_BACK}"


async def _already_imported(session: AsyncSession, paths: seed.SeedPaths) -> dict[str, Any] | None:
    """What an earlier attempt imported, when the exemplar records are exactly its import;
    otherwise ``None``. Reads only."""
    report = await seed.import_seed(session, paths=paths)
    await session.rollback()
    if not report.already:
        return None
    return {
        "skipped": "Taste profile already built",
        "exemplars": report.entries,
        "profile_id": report.profile_id,
        "sha256": report.profile_sha256,
    }


async def _library_read(ctx: JobContext) -> dict[str, Any]:
    """Stage the library's posters and make them training posters, with no profile built."""
    started = time.perf_counter()
    paths = seed.SeedPaths.from_settings()
    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            found = await read_preview(session)
            if found.refusal is not None:
                raise PermanentJobError(found.refusal)
            movies: list[seed.LibraryMovie] = []
            if found.staged is None:
                try:
                    mapper = await library_folders.mapper(session)
                    movies = await seed.load_library(session, mapper)
                except (PathMappingError, seed.SeedError) as exc:
                    raise PermanentJobError(str(exc)) from exc
            await session.commit()

        # A staged set already on disk is used as it is, as the seed does.
        library: dict[str, Any] | None = None
        if found.staged is None:
            library = (await ctx.gpu(READ_FUNCTION, {"movies": movies}))["library"]

        async with sessions() as session:
            await jump_start.lock(session)
            if not (await jump_start.read(session)).hand_picked:
                # The owner's answer changed while the posters were read: they are a tool's.
                raise JobCancelledError("Canceled")
            report = await seed.import_posters(session, paths=paths)
            if report.problems:
                await session.rollback()
                for problem in report.problems:
                    logger.error("TASTE | job %d: library not imported: %s", ctx.job_id, problem)
                raise PermanentJobError(NOT_IMPORTED.format(count=len(report.problems)))
            build: Job | None = None
            if report.created:
                await rebuild.lock_first_profile(session)
                liked = await feedback.active_positive_count(session)
                if await rebuild.could_publish(session, liked):
                    build, _ = await add_rebuild(session, await exemplars.revision(session))
            await session.commit()
        logger.info(
            "TASTE | job %d: %d library posters read, %d made training posters",
            ctx.job_id,
            report.entries,
            report.created,
        )
        return {
            "skipped": None,
            "message": POSTERS_READ.format(count=report.entries),
            "reused": found.staged is not None,
            "library": library,
            "exemplars": report.created,
            "rebuild_job_id": build.id if build is not None else None,
            "seconds": round(time.perf_counter() - started, 1),
        }
    finally:
        await engine.dispose()


async def taste_seed(ctx: JobContext) -> dict[str, Any]:
    if ctx.payload == READ_ONLY:
        return await _library_read(ctx)
    started = time.perf_counter()
    paths = seed.SeedPaths.from_settings()
    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            if (refusal := await seed.exemplar_refusal(session)) is not None:
                done = await _already_imported(session, paths)
                if done is not None:
                    return done
                raise PermanentJobError(refusal)
            reuse = await asyncio.to_thread(paths.staged_set_exists)
            movies: list[seed.LibraryMovie] = []
            if not reuse:
                if (written := await seed.library_written(session)) is not None:
                    raise PermanentJobError(written)
                try:
                    mapper = await library_folders.mapper(session)
                    movies = await seed.load_library(session, mapper)
                except (PathMappingError, seed.SeedError) as exc:
                    raise PermanentJobError(str(exc)) from exc
            engine_values = await engine_settings.payload(session)
            await session.commit()

        if missing := seed.missing_models():
            raise PermanentJobError(missing_models(missing))

        # Reading, staging, and building decode images, which only the GPU child does.
        built = await ctx.gpu(
            CHILD_FUNCTION,
            {"movies": None if reuse else movies, "engine": engine_values},
        )

        async with sessions() as session:
            report = await seed.import_seed(session, paths=paths)
            if report.problems:
                await session.rollback()
                for problem in report.problems:
                    logger.error("TASTE | job %d: seed not imported: %s", ctx.job_id, problem)
                raise PermanentJobError(
                    "The taste profile could not be saved. "
                    f"Problems: {len(report.problems)} (listed in the log)"
                )
            await session.commit()
        logger.info(
            "TASTE | job %d: seeded %d exemplars, profile %s (%s)",
            ctx.job_id,
            report.created,
            report.profile_id,
            (report.profile_sha256 or "")[:12],
        )
        return {
            "skipped": None,
            "reused": built["reused"],
            "library": built["library"],
            "exemplars": built["exemplars"],
            "title_boxes": built["title_boxes"],
            "profile_id": report.profile_id,
            "sha256": report.profile_sha256,
            "build_seconds": built["seconds"],
            "seconds": round(time.perf_counter() - started, 1),
        }
    finally:
        await engine.dispose()


TASTE_SEED = JobKind(
    KIND,
    "gpu",
    handler=taste_seed,
    max_attempts=2,
    timeout_s=60 * 60,
    dedupe_key=KIND,
)


async def latest(session: AsyncSession) -> Job | None:
    """The newest job that builds the first profile, whatever its state. A read of the
    library that builds none (:data:`READ_ONLY`) is not one."""
    return await session.scalar(
        select(Job)
        .where(Job.kind == KIND, Job.payload != READ_ONLY)
        .order_by(Job.id.desc())
        .limit(1)
    )


async def in_flight(session: AsyncSession) -> bool:
    """Whether the library's posters are being read, or are about to be."""
    return bool(
        await session.scalar(select(exists().where(Job.kind == KIND, Job.state.in_(ACTIVE_STATES))))
    )


async def add_seed(session: AsyncSession) -> tuple[Job, bool]:
    """Queue the seed in the caller's transaction (not committed). One already queued or
    running is returned instead."""
    return await queue.add_job(session, TASTE_SEED, {})


async def add_read(session: AsyncSession) -> tuple[Job, bool]:
    """Queue the read of the library that builds no profile, ahead of the queued runs, in the
    caller's transaction (not committed)."""
    return await queue.add_job(session, TASTE_SEED, READ_ONLY, priority=FIRST_PROFILE_PRIORITY)


@dataclass(frozen=True)
class Preview:
    """What a seed would use, and why it cannot run, if it cannot. Reads only."""

    movie_ids: list[int]
    """The movies whose library poster a seed reads, in the order it reads them."""
    staged: int | None
    """The exemplars of a staged set already on disk (the seed builds from it); else None."""
    exemplars: int
    refusal: str | None
    job: Job | None


@dataclass(frozen=True)
class ReadPreview:
    """What a read without a build would use, and why it cannot run, if it cannot."""

    posters: int
    """The library posters it makes training posters of, at most."""
    staged: int | None
    refusal: str | None


async def _library_or_staged(
    session: AsyncSession, movie_ids: list[int]
) -> tuple[int | None, str | None]:
    """The size of the staged set already on disk, if there is one, and why neither it nor
    the library can be read, or ``None``."""
    paths = seed.SeedPaths.from_settings()
    if await asyncio.to_thread(paths.staged_set_exists):
        try:
            return len(await asyncio.to_thread(seed.load_staged_weights, paths)), None
        except (seed.SeedError, OSError, ValueError, KeyError) as exc:
            return None, describe_error(exc)
    if not await session.scalar(select(Movie.id).limit(1)):
        return None, NOT_SYNCED
    if (written := await seed.library_written(session)) is not None:
        return None, written
    if not movie_ids:
        name = str(await app_settings.read(session, "poster_file_name"))
        return None, (
            f"No posters named {name} found in the movie folders. Set the poster file name "
            "in Settings, Automation, then sync the library."
        )
    try:
        await library_folders.mapper(session)
    except PathMappingError as exc:
        return None, str(exc)
    return None, None


async def read_preview(session: AsyncSession) -> ReadPreview:
    """What :func:`add_read`'s job would do now. Allowed while there has never been a
    profile; training posters that already exist do not stand in its way. Reads only."""
    movie_ids = await seed.recorded_posters(session)
    if not await rebuild.is_first(session):
        return ReadPreview(len(movie_ids), None, PROFILE_EXISTS)
    staged, refusal = await _library_or_staged(session, movie_ids)
    return ReadPreview(len(movie_ids) if staged is None else staged, staged, refusal)


async def preview(session: AsyncSession) -> Preview:
    movie_ids = await seed.recorded_posters(session)
    exemplar_count = int(await session.scalar(select(func.count()).select_from(Exemplar)) or 0)
    job = await latest(session)
    staged: int | None = None
    refusal = await seed.exemplar_refusal(session)
    if refusal is None and (missing := await asyncio.to_thread(seed.missing_models)):
        refusal = missing_models(missing)
    if refusal is None:
        staged, refusal = await _library_or_staged(session, movie_ids)
    return Preview(movie_ids, staged, exemplar_count, refusal, job)
