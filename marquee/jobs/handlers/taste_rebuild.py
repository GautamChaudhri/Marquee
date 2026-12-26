"""The ``taste_rebuild`` job: build the taste profile from the active exemplars and publish it.

The handler runs in the worker, as ``poster_run``'s does: it reads the exemplars, stages
their kept images into a build folder of its own, calls the GPU child (which runs the trainer
and never touches the database), checks the result, and publishes it
(:mod:`marquee.taste.rebuild`). Every step is safe to repeat: a profile an earlier attempt
built and kept is published without building again, and ``TASTE_PROFILE_PATH`` always holds a
complete profile, the old one or the new one.

A rebuild that published a profile then trains the residual for it
(:func:`marquee.taste.residuals.train`): the engine binds an artifact to one profile, so
without a training straight after, runs would fall back to the weighted scorer. A training
that fails or raises never fails the rebuild; the job's result says what it did. Then it
queues the taste map of the new profile (:mod:`marquee.jobs.handlers.taste_map`), on the
same terms: a failure to queue is logged and goes into the result.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import shutil
import time
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee.cancellation import JobCancelledError
from marquee.config import pipeline_settings, settings
from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import Job
from marquee.db.models.taste import PROFILE_SOURCE_REBUILD
from marquee.jobs import queue
from marquee.jobs.handlers.taste_map import add_map
from marquee.jobs.registry import JobContext, JobDataError, JobKind, PermanentJobError
from marquee.library import engine_settings
from marquee.taste import exemplars, feedback, rebuild, residuals

logger = logging.getLogger(__name__)

CHILD_FUNCTION = "marquee.jobs.handlers.gpu:taste_rebuild"
FIRST_PROFILE_PRIORITY = 10
"""The priority of what makes the first taste profile: ahead of the queued runs (0), which wait
in the same class and could otherwise hold it back until the last of them."""
_REVISION = re.compile(r"[0-9a-f]{64}")


def _payload(payload: dict[str, Any]) -> tuple[str, bool]:
    revision = payload.get("revision")
    force = payload.get("force", False)
    if not isinstance(revision, str) or not _REVISION.fullmatch(revision):
        raise JobDataError("the payload needs the exemplar revision to build")
    if not isinstance(force, bool):
        raise JobDataError("the payload's force must be true or false")
    return revision, force


def _remove(build_dir: Path) -> None:
    if build_dir.is_dir() and not build_dir.is_symlink():
        shutil.rmtree(build_dir, ignore_errors=True)


async def _publish(
    sessions: async_sessionmaker[AsyncSession],
    plan: rebuild.BuildPlan,
    sha256: str,
    job_id: int,
    build_dir: Path,
) -> dict[str, Any]:
    """Put the kept profile over ``TASTE_PROFILE_PATH``, then make its row the active one.

    File first: a crash in between leaves a complete profile in place whose row is not
    active yet, which the doctor reports and the job's next attempt finishes.
    """
    file_name = f"{sha256}{rebuild.PROFILE_SUFFIX}"
    destination = Path(pipeline_settings.TASTE_PROFILE_PATH)
    await asyncio.to_thread(rebuild.install, file_name, sha256, destination)
    async with sessions() as session:
        previous = await rebuild.active_profile(session)
        row = await rebuild.register(
            session,
            sha256=sha256,
            revision=plan.revision,
            source=PROFILE_SOURCE_REBUILD,
            positives=len(plan.positives),
            negatives=len(plan.negatives),
            movie_ids=plan.movie_ids,
            file_name=file_name,
            job_id=job_id,
        )
        keep = await rebuild.kept_names(session)
        await session.commit()
        profile_id, previous_id = row.id, previous.id if previous is not None else None
    await asyncio.to_thread(_remove, build_dir)
    pruned = await asyncio.to_thread(rebuild.prune, keep)
    logger.info(
        "TASTE | profile %d (%s) published: %d positives, %d negatives; %d old cop%s removed",
        profile_id,
        sha256[:12],
        len(plan.positives),
        len(plan.negatives),
        len(pruned),
        "y" if len(pruned) == 1 else "ies",
    )
    return {
        "profile_id": profile_id,
        "previous_profile_id": previous_id,
        "sha256": sha256,
        "positives": len(plan.positives),
        "negatives": len(plan.negatives),
        "pruned": pruned,
    }


async def _train(sessions: async_sessionmaker[AsyncSession], job_id: int) -> dict[str, Any]:
    """Train the residual for the profile just published. Never raises: what happened goes
    into the rebuild's result."""
    try:
        async with sessions() as session:
            return (await residuals.train(session, job_id=job_id)).to_dict()
    except Exception as exc:  # a boundary: the rebuild already published its profile
        logger.exception("TASTE | job %d: the residual training after the rebuild failed", job_id)
        return {"outcome": "failed", "error": f"{type(exc).__name__}: {exc}"[:500]}


async def _queue_map(
    sessions: async_sessionmaker[AsyncSession], job_id: int, sha256: str
) -> dict[str, Any]:
    """Queue the taste map of the profile just published. Never raises."""
    try:
        async with sessions() as session:
            job, created = await add_map(session, sha256)
            await session.commit()
            return {"job_id": job.id, "created": created}
    except Exception as exc:  # a boundary: the rebuild already published its profile
        logger.exception("TASTE | job %d: queueing the taste map after the rebuild failed", job_id)
        return {"outcome": "failed", "error": f"{type(exc).__name__}: {exc}"[:500]}


async def taste_rebuild(ctx: JobContext) -> dict[str, Any]:
    revision, force = _payload(ctx.payload)
    started = time.perf_counter()
    build_dir = settings.taste_build_dir / str(ctx.job_id)
    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            current = await exemplars.revision(session)
            active = await rebuild.active_profile(session)
            await session.commit()
        base: dict[str, Any] = {"revision": revision}
        marker = await asyncio.to_thread(rebuild.read_marker, build_dir)
        if revision != current:
            await asyncio.to_thread(_remove, build_dir)
            async with sessions() as session:
                liked = await feedback.active_positive_count(session)
                queued = await rebuild.could_publish(session, liked)
            # A change that leaves too few liked posters for a first profile queued none.
            why = "Replaced by a newer rebuild" if queued else rebuild.too_few_liked(liked)
            return {**base, "skipped": why, "current_revision": current}
        if (
            active is not None
            and active.revision == current
            and (not force or (marker is not None and marker[1] == active.sha256))
        ):
            # Up to date, or an earlier attempt published this build and stopped before
            # cleaning up.
            await asyncio.to_thread(_remove, build_dir)
            if not await asyncio.to_thread(rebuild.profile_exists):
                # The file runs read is gone (a restored database, a removed file): its kept
                # copy goes back.
                destination = Path(pipeline_settings.TASTE_PROFILE_PATH)
                try:
                    await asyncio.to_thread(
                        rebuild.install, active.file_name, active.sha256, destination
                    )
                except (rebuild.ProfileError, OSError):
                    logger.warning(
                        "TASTE | job %d: no usable copy of profile %d; building it again",
                        ctx.job_id,
                        active.id,
                    )
                else:
                    return {
                        **base,
                        "skipped": None,
                        "built": False,
                        "reinstalled": True,
                        "profile_id": active.id,
                        "sha256": active.sha256,
                    }
            else:
                return {
                    **base,
                    "skipped": "Up to date",
                    "profile_id": active.id,
                    "sha256": active.sha256,
                }

        async with sessions() as session:
            try:
                plan = await rebuild.plan_build(session)
            except rebuild.TooFewPostersError as exc:
                # Ordinary with a small library: nothing failed, and the profile in use stays.
                await session.rollback()
                await asyncio.to_thread(_remove, build_dir)
                return {**base, "skipped": str(exc)}
            except rebuild.RebuildRefusedError as exc:
                raise PermanentJobError(str(exc)) from exc
            # The trainer measures exemplars with the text reader: its rules as saved now.
            engine_values = await engine_settings.payload(session)
            await session.commit()
        sha256: str | None = None
        if marker is not None and marker[0] == plan.revision:
            with contextlib.suppress(rebuild.ProfileError, OSError):
                kept = rebuild.profile_copy(f"{marker[1]}{rebuild.PROFILE_SUFFIX}")
                await asyncio.to_thread(rebuild.verify_built, kept, plan)
                sha256 = marker[1]
                logger.info(
                    "TASTE | job %d: publishing the profile an earlier attempt built", ctx.job_id
                )
        built = sha256 is None
        if built:
            await asyncio.to_thread(rebuild.stage, plan, build_dir)
            positive_weights, negative_weights = plan.weights()
            try:
                await ctx.gpu(
                    CHILD_FUNCTION,
                    {
                        "build": build_dir.name,
                        "positive_weights": positive_weights,
                        "negative_weights": negative_weights,
                        "engine": engine_values,
                    },
                )
            except JobCancelledError:
                await asyncio.to_thread(_remove, build_dir)
                raise
            output = build_dir / rebuild.BUILT
            try:
                facts = await asyncio.to_thread(rebuild.verify_built, output, plan)
            except rebuild.ProfileError as exc:
                raise PermanentJobError(str(exc)) from exc
            await asyncio.to_thread(rebuild.keep_copy, output, facts.sha256)
            await asyncio.to_thread(rebuild.mark_built, build_dir, plan.revision, facts.sha256)
            sha256 = facts.sha256
        published = await _publish(sessions, plan, sha256, ctx.job_id, build_dir)
        trained = await _train(sessions, ctx.job_id)
        mapped = await _queue_map(sessions, ctx.job_id, sha256)
        return {
            **base,
            "skipped": None,
            "built": built,
            **published,
            "movies": len(plan.movie_ids),
            "residual": trained,
            "taste_map": mapped,
            "seconds": round(time.perf_counter() - started, 1),
        }
    finally:
        await engine.dispose()


TASTE_REBUILD = JobKind(
    "taste_rebuild",
    "gpu",
    handler=taste_rebuild,
    max_attempts=2,
    timeout_s=15 * 60,
    dedupe_key="taste_rebuild:{revision}",
)


async def add_rebuild(
    session: AsyncSession, revision: str, *, force: bool = False, event_id: int | None = None
) -> tuple[Job, bool]:
    """Queue a rebuild of this exemplar revision in the caller's transaction (not committed).

    A rebuild of the same revision already queued or running is returned instead. One that
    would make the first profile goes ahead of the queued runs.
    """
    payload: dict[str, Any] = {"revision": revision, "force": force}
    if event_id is not None:
        payload["event_id"] = event_id
    priority = FIRST_PROFILE_PRIORITY if await rebuild.is_first(session) else 0
    return await queue.add_job(session, TASTE_REBUILD, payload, priority=priority)


async def enqueue_rebuild(session: AsyncSession, *, force: bool = False) -> tuple[Job, bool]:
    """Queue a rebuild of the current exemplar revision, and commit."""
    job, created = await add_rebuild(session, await exemplars.revision(session), force=force)
    await session.commit()
    return job, created
