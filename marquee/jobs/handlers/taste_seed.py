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
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import Exemplar, Job, Movie
from marquee.db.models.job import ACTIVE_STATES
from marquee.fs.paths import PathMappingError
from marquee.jobs import queue
from marquee.jobs.gpu_child import describe_error
from marquee.jobs.registry import JobContext, JobKind, PermanentJobError
from marquee.library import app_settings, engine_settings, library_folders
from marquee.ml.model_manifest import PUT_BACK
from marquee.taste import seed

logger = logging.getLogger(__name__)

KIND = "taste_seed"
CHILD_FUNCTION = "marquee.jobs.handlers.gpu:taste_seed"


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


async def taste_seed(ctx: JobContext) -> dict[str, Any]:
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
    """The newest ``taste_seed`` job, whatever its state."""
    return await session.scalar(
        select(Job).where(Job.kind == KIND).order_by(Job.id.desc()).limit(1)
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


async def preview(session: AsyncSession) -> Preview:
    movie_ids = await seed.recorded_posters(session)
    exemplar_count = int(await session.scalar(select(func.count()).select_from(Exemplar)) or 0)
    job = await latest(session)
    paths = seed.SeedPaths.from_settings()
    staged: int | None = None
    refusal = await seed.exemplar_refusal(session)
    if refusal is None and (missing := await asyncio.to_thread(seed.missing_models)):
        refusal = missing_models(missing)
    if refusal is None and await asyncio.to_thread(paths.staged_set_exists):
        try:
            staged = len(await asyncio.to_thread(seed.load_staged_weights, paths))
        except (seed.SeedError, OSError, ValueError, KeyError) as exc:
            refusal = describe_error(exc)
    elif refusal is None:
        if not await session.scalar(select(Movie.id).limit(1)):
            refusal = "Library not synced yet"
        elif (written := await seed.library_written(session)) is not None:
            refusal = written
        elif not movie_ids:
            name = str(await app_settings.read(session, "poster_file_name"))
            refusal = (
                f"No posters named {name} found in the movie folders. Set the poster file name "
                "in Settings, Automation, then sync the library."
            )
        else:
            try:
                await library_folders.mapper(session)
            except PathMappingError as exc:
                refusal = str(exc)
    return Preview(movie_ids, staged, exemplar_count, refusal, job)
