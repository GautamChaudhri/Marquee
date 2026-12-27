"""The ``poster_run`` job: one movie through the pipeline, with its run record; and the
``poster_run_masked`` job: the same run against the active profile without the movie's own
exemplars, for a blind evaluation.

The handler runs in the worker and does the database work around the GPU child's: it reads
the movie, starts the run record and commits, awaits the child (which never touches the
database) with a plain JSON payload, then reads the archive the pipeline left in the run's
folder, hashes the downloads, and completes the record. Every step is safe to repeat: a
second attempt of the job reuses the run's row and starts its folder over.

Once the run is recorded, the copies the engine sorted into its stage folders are deleted
(:func:`marquee.artwork.runs.remove_stage_folders`): nothing outside the engine reads them.
A run of the product loop then fetches a large copy of each ranked poster for the web app
(:mod:`marquee.artwork.large`). The run is complete by then, and a copy that cannot be
fetched changes nothing about it.

A ``poster_run`` is ranked or unranked, as the ``run_type`` setting says when it starts. An
unranked one (:mod:`marquee.pipeline.unranked`) shows every poster by design and names no
pick, so no policy deploys and no large copy is fetched ahead; it needs no taste profile. A
masked run is always ranked.

Both kinds hand the child the active profile's and residual artifact's identity, so the
engine ranks with the active residual when it is compatible. A masked run also hands it the
exemplars to leave out; it is never part of the product loop (no deploy policy), a movie
keeps only its newest one, and when it belongs to an evaluation it records where the
owner's poster landed (:mod:`marquee.taste.evaluation`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee.artwork import large, runs
from marquee.cancellation import JobCancelledError
from marquee.config import settings
from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import Evaluation, Job, Movie, PosterRun, ResidualTraining
from marquee.db.models.job import ACTIVE_STATES
from marquee.db.models.run import RUN_COMPLETED, RUN_RANKED, RUN_UNRANKED
from marquee.db.models.taste import POLARITY_POSITIVE
from marquee.integrations.http_proxy import ProxySettings
from marquee.integrations.sources.candidate import SourceRef
from marquee.jobs import batch, queue
from marquee.jobs.gpu_child import describe_error, describe_for_log
from marquee.jobs.handlers.poster_write import WriteRefusedError, queue_policy_deploy
from marquee.jobs.registry import (
    JobContext,
    JobDataError,
    JobKind,
    PermanentJobError,
    timed_out,
)
from marquee.library import (
    app_settings,
    connections,
    engine_settings,
    poster_sources,
    proxy_settings,
    text_profiles,
)
from marquee.taste import evaluation, exemplars, rebuild, residuals

logger = logging.getLogger(__name__)

CHILD_FUNCTION = "marquee.jobs.handlers.gpu:poster_run"
UNRANKED_CHILD_FUNCTION = "marquee.jobs.handlers.gpu:poster_run_unranked"
STOPPED = "The job ended before the run finished"


def movie_id_of(payload: dict[str, Any]) -> int:
    value = payload.get("movie_id")
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise JobDataError("the payload needs a movie_id")
    return value


def evaluation_id_of(payload: dict[str, Any]) -> int | None:
    value = payload.get("evaluation_id")
    if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 1):
        raise JobDataError("the payload's evaluation_id must be a positive whole number")
    return value


def child_payload(
    movie: Movie,
    run_folder: str,
    *,
    profile: dict[str, Any] | None = None,
    residual: dict[str, Any] | None = None,
    mask: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """What the child needs: the folder, the movie, the four text-gate fields, the active
    profile's and residual artifact's identity, and for a masked run what to leave out."""
    payload: dict[str, Any] = {
        "run_folder": run_folder,
        "movie_id": movie.id,
        "title": movie.title,
        "tmdb_id": movie.tmdb_id,
        "director": movie.director,
        "production_companies": list(movie.production_companies or []),
        "tagline": movie.tagline,
        "tmdb_titles": movie.tmdb_titles,
        "profile": profile,
        "residual": residual,
    }
    if mask is not None:
        payload["mask"] = mask
    return payload


async def identities(
    session: AsyncSession,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The active profile's and the active residual artifact's ``{"id", "sha256",
    "file_name"}``, as the child takes them. An artifact is passed only with its profile."""
    profile = await rebuild.active_profile(session)
    if profile is None:
        return None, None
    artifact = await session.scalar(select(ResidualTraining).where(ResidualTraining.is_active))
    residual = (
        {"id": artifact.id, "sha256": artifact.artifact_sha256, "file_name": artifact.file_name}
        if artifact is not None and artifact.artifact_sha256 and artifact.file_name
        else None
    )
    return {"id": profile.id, "sha256": profile.sha256, "file_name": profile.file_name}, residual


async def mask_of(session: AsyncSession, movie: Movie) -> dict[str, list[str]]:
    """The exemplars a masked run of ``movie`` leaves out: every active one of the movie, by
    the name the profile knows it under (a positive's staged name, a negative's kept name).
    A movie with no active positive cannot be measured blind."""
    rows = [row for row in await exemplars.active(session) if row.movie_id == movie.id]
    positives = sorted({row.staged_name for row in rows if row.polarity == POLARITY_POSITIVE})
    negatives = sorted({row.file_name for row in rows if row.polarity != POLARITY_POSITIVE})
    if not positives:
        raise PermanentJobError(
            f"{movie.title} has no liked training poster, so a blind run is not possible"
        )
    return {"positives": [name for name in positives if name], "negatives": negatives}


async def _cancel_was_asked(session: AsyncSession, job_id: int) -> bool:
    asked = await session.scalar(select(Job.cancel_requested).where(Job.id == job_id))
    await session.commit()
    return bool(asked)


async def _end_run(
    sessions: async_sessionmaker[AsyncSession], ctx: JobContext, run_id: int, exc: BaseException
) -> None:
    """Record why the run ended without completing."""
    async with sessions() as session:
        if isinstance(exc, JobCancelledError):
            # Asked to cancel: the run is cancelled and its folder goes. A worker that is
            # stopping puts the job back instead; its next attempt starts the run over.
            if await _cancel_was_asked(session, ctx.job_id):
                await runs.cancel(session, run_id)
        elif isinstance(exc, asyncio.CancelledError):
            # A timeout, or a stopping worker that gave up waiting.
            await runs.fail(session, run_id, STOPPED)
        else:
            await runs.fail(session, run_id, describe_error(exc))


async def _policy(
    sessions: async_sessionmaker[AsyncSession], movie_id: int, pick_id: int | None
) -> dict[str, Any] | None:
    """Queue the deploy the deploy policy calls for. The run is already complete, so a refusal is
    reported in the result rather than failing the run."""
    if pick_id is None:
        return None
    async with sessions() as session:
        try:
            return await queue_policy_deploy(session, movie_id, pick_id)
        except WriteRefusedError as exc:
            return {"queued": False, "note": str(exc)}


async def _drop_stage_folders(run_id: int, folder: str) -> None:
    """Delete the copies the engine sorted into stage folders, now that the run is recorded.
    Never fails the job: a folder left behind is swept by retention's ``run_copies`` rule."""
    try:
        removed = await asyncio.to_thread(runs.remove_stage_folders, folder)
    except Exception as exc:
        logger.warning("RUN | %d: stage folders stay: %s", run_id, describe_for_log(exc))
        return
    if removed:
        logger.info("RUN | %d: stage folders removed: %s", run_id, ", ".join(removed))


def source_cache_name(run_id: int) -> str:
    """The folder under the sources cache that holds one run's fetched files."""
    return f"{run_id:08d}"


def source_cache(run_id: int) -> Path:
    return settings.sources_cache_dir / source_cache_name(run_id)


async def _drop_source_cache(run_id: int) -> None:
    """Delete what the run fetched from fanart.tv and Mediux, now that it is recorded and its
    large copies are made. A folder left behind is swept by retention's ``source_cache``
    rule."""
    with contextlib.suppress(OSError):
        await asyncio.to_thread(shutil.rmtree, source_cache(run_id), True)


async def _large_copies(
    run_id: int, folder: str, read: runs.RunFolder, proxy: ProxySettings | None
) -> dict[str, int] | None:
    """Fetch a large copy of each ranked poster that was downloaded, best first; what the
    result reports. Never fails the job: the run is complete, and the copies are extra."""
    ranked = sorted(
        (c for c in read.candidates if c.rank is not None and c.sha256 is not None),
        key=lambda c: c.rank or 0,
    )
    if not ranked:
        return None
    sources = [
        SourceRef(c.source_file, c.provider, c.provider_ref, dict(c.provider_meta)) for c in ranked
    ]
    try:
        copies = await large.fetch_large(
            folder, sources, source_cache=source_cache(run_id), proxy=proxy
        )
    except Exception as exc:
        logger.warning("RUN | %d: no large copies: %s", run_id, describe_for_log(exc))
        return {"saved": 0, "failed": len(ranked)}
    for source_file, reason in copies.failed.items():
        logger.warning("RUN | %d: no large copy of %s: %s", run_id, source_file, reason)
    logger.info(
        "RUN | %d: %d large copies kept, %d left out",
        run_id,
        len(copies.saved),
        len(copies.failed),
    )
    return {"saved": len(copies.saved), "failed": len(copies.failed)}


def _unranked_part(counts: dict[str, Any]) -> dict[str, Any]:
    """What an unranked run's result adds: its type, and how much it shows."""
    return {
        "run_type": RUN_UNRANKED,
        "posters": counts.get("posters", 0),
        "designs": counts.get("designs", 0),
    }


async def _recorded(session: AsyncSession, run: PosterRun, movie: Movie) -> dict[str, Any]:
    """The result of a run that already completed, from its record. Nothing is changed."""
    candidates = await runs.candidates_of(session, run.id)
    ranked = [runs.candidate_row(c) for c in candidates if c.rank is not None]
    pick = next((c for c in candidates if c.is_pick), None)
    await session.commit()
    return {
        "run_id": run.id,
        "movie_id": movie.id,
        "title": movie.title,
        "run_folder": run.run_folder,
        "status": run.engine_status,
        "counts": run.counts or {},
        "stages": run.stages or [],
        "ranked_total": len(ranked),
        "ranked": ranked[: runs.RANKED_SHOWN],
        "pick": {"candidate_id": pick.id, **runs.candidate_row(pick)} if pick else None,
        "deploy": None,
        "large": None,
        "seconds": 0.0,
        "already_completed": True,
        **(_unranked_part(run.counts or {}) if run.run_type == RUN_UNRANKED else {}),
    }


async def engine_of(
    session: AsyncSession, payload: dict[str, Any], movie_id: int | None = None
) -> dict[str, Any]:
    """The engine values for this run: a blind evaluation's masked run uses the ones the
    evaluation recorded when it was queued, so a save while it runs cannot mix two
    configurations; any other run uses the ones saved now, with the text policy the
    resolver gives for its movie."""
    evaluation_id = evaluation_id_of(payload)
    if evaluation_id is not None:
        row = await session.get(Evaluation, evaluation_id)
        if row is not None and row.engine is not None:
            return engine_settings.for_movie(row.engine, movie_id)
    return await engine_settings.payload(session, movie_id)


async def _tmdb_token(session: AsyncSession) -> str:
    """TMDB's token as stored now; a run without one cannot fetch a single candidate."""
    try:
        token = await connections.resolve_tmdb_token(session)
    except connections.ConnectionDetailsError as exc:
        raise PermanentJobError(str(exc)) from exc
    if not token:
        raise PermanentJobError("TMDB is not set. Enter its token in Settings, Connections.")
    return token


async def _run(
    ctx: JobContext, sessions: async_sessionmaker[AsyncSession], *, masked: bool
) -> dict[str, Any]:
    """One run of the movie in the payload, normal or masked; the job's result."""
    movie_id = movie_id_of(ctx.payload)
    started = time.perf_counter()
    async with sessions() as session:
        movie = await session.get(Movie, movie_id)
        if movie is None:
            raise PermanentJobError("Movie not found")
        done = await runs.run_for_job(session, ctx.job_id)
        if done is not None and done.state == RUN_COMPLETED:
            # An earlier attempt completed the run and the job ended before it said so
            # (a worker killed in between). Its candidates may already have feedback and
            # a deploy queued: return what was recorded, and change nothing.
            logger.info("RUN | %d: already completed; not run again", done.id)
            return await _recorded(session, done, movie)
        reason = runs.ineligible_reason(movie)
        if reason is not None:
            raise PermanentJobError(reason)
        mask = await mask_of(session, movie) if masked else None
        # Read as the run starts, like the engine values below: a job queued before the
        # setting changed runs as it says now. The run keeps what it ran as.
        run_type = RUN_RANKED if masked else await app_settings.read(session, "run_type")
        unranked = run_type == RUN_UNRANKED
        profile, residual = (None, None) if unranked else await identities(session)
        if masked and profile is None:
            raise PermanentJobError("No taste profile exists")
        token = await _tmdb_token(session)
        run = await runs.start(
            session, job_id=ctx.job_id, movie=movie, masked=masked, run_type=run_type
        )
        run_id, folder, title = run.id, run.run_folder, movie.title
        payload = child_payload(movie, folder, profile=profile, residual=residual, mask=mask)
        # Read for each run, so a token saved on the Settings page reaches the next run; it
        # goes to the child through the pipe only, never into a stored payload or a log.
        payload["tmdb_token"] = token
        # The engine values for this run, read for each run so a save on the Settings page
        # reaches the next one; the child sets them for this job alone.
        payload["engine"] = await engine_of(session, ctx.payload, movie.id)
        # An unranked run reads no text, so it has no policy to be sorted again under.
        text_policy = (
            None
            if unranked
            else text_profiles.policy_payload(
                text_profiles.policy_from_payload(payload["engine"].get("text"))
            )
        )
        # The poster sources beside TMDB: an evaluation's runs use the switches it recorded,
        # every other run the ones saved now. fanart.tv's keys go through the pipe only.
        on = (
            poster_sources.recorded_switches(payload["engine"])
            if evaluation_id_of(ctx.payload) is not None
            else await poster_sources.switches(session)
        )
        payload["sources"] = await poster_sources.run_payload(session, on)
        # Whether the run keeps the full text-reading trace (Settings, General, Logging).
        payload["run_diagnostics"] = await app_settings.read(session, "run_diagnostics")
        payload["source_cache"] = source_cache_name(run_id)
        # The outbound proxy saved now, for TMDB, the poster sources, and every download of
        # this run. Its password goes to the child through the pipe only, like the token.
        proxy = await proxy_settings.current(session)
        payload["proxy"] = proxy.to_payload() if proxy is not None else None
    logger.info(
        "RUN | %d: movie %d (%s) in %s%s%s",
        run_id,
        movie_id,
        title,
        folder,
        ", unranked" if unranked else "",
        f", masked: {len(mask['positives'])} positive(s) and {len(mask['negatives'])} "
        "negative(s) left out"
        if mask
        else "",
    )
    try:
        function = UNRANKED_CHILD_FUNCTION if unranked else CHILD_FUNCTION
        result = runs.ChildResult.from_dict(await ctx.gpu(function, payload))
        read = await asyncio.to_thread(runs.read_run_folder, runs.run_dir(folder), run_type)
        async with sessions() as session:
            await runs.complete(session, run_id, result, read, text_policy=text_policy)
            pick = await runs.pick_of(session, run_id)
            pick_id = pick.id if pick is not None else None
    except BaseException as exc:
        with contextlib.suppress(Exception):
            await _end_run(sessions, ctx, run_id, exc)
        await _drop_source_cache(run_id)
        raise
    # An unranked run leaves no stage folder, has no pick for the policy, and ranked nothing
    # to fetch a large copy of: each of these three then does nothing.
    await _drop_stage_folders(run_id, folder)
    deployed = None if masked else await _policy(sessions, movie_id, pick_id)
    try:
        copies = None if masked else await _large_copies(run_id, folder, read, proxy)
    finally:
        await _drop_source_cache(run_id)
    pick_row = next((row for row in read.ranked if row["file"] == result.pick_file), None)
    return {
        "run_id": run_id,
        "movie_id": movie_id,
        "title": title,
        "run_folder": folder,
        "status": result.status,
        "counts": result.counts,
        "providers": read.providers,
        "stages": result.stages,
        "scorer": result.scorer,
        "ranked_total": read.ranked_total,
        "ranked": read.ranked,
        "pick": {"candidate_id": pick_id, **pick_row} if pick_row else None,
        "deploy": deployed,
        "large": copies,
        "masked": masked,
        **(_unranked_part(result.counts) if unranked else {}),
        "seconds": round(time.perf_counter() - started, 1),
    }


async def poster_run(ctx: JobContext) -> dict[str, Any]:
    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        return await _run(ctx, sessions, masked=False)
    finally:
        await engine.dispose()


async def _is_requeue(sessions: async_sessionmaker[AsyncSession], ctx: JobContext) -> bool:
    """A stopping worker puts the job back: its next attempt records the outcome."""
    async with sessions() as session:
        return not await _cancel_was_asked(session, ctx.job_id)


def _why_it_ended(ctx: JobContext, exc: BaseException) -> str:
    """What an evaluation records for a blind run that did not finish."""
    if isinstance(exc, asyncio.CancelledError):
        # The worker sets the cancel signal before it gives up on a job it was asked to stop.
        # Without the signal, the job's time ran out.
        if ctx.timeout_s is not None and not ctx.cancel.is_set():
            return timed_out(ctx.timeout_s)
        return "Canceled"
    return describe_error(exc)


async def masked_run(ctx: JobContext) -> dict[str, Any]:
    """A masked run of one movie, and its evaluation's result when it belongs to one."""
    movie_id = movie_id_of(ctx.payload)
    evaluation_id = evaluation_id_of(ctx.payload)
    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        try:
            result = await _run(ctx, sessions, masked=True)
        except BaseException as exc:
            if evaluation_id is not None and not (
                isinstance(exc, JobCancelledError) and await _is_requeue(sessions, ctx)
            ):
                with contextlib.suppress(Exception):
                    async with sessions() as session:
                        run = await runs.run_for_job(session, ctx.job_id)
                        await evaluation.record_failure(
                            session,
                            evaluation_id,
                            movie_id,
                            run_id=run.id if run is not None else None,
                            reason=_why_it_ended(ctx, exc),
                        )
            raise
        run_id = result["run_id"]
        async with sessions() as session:
            removed = await runs.remove_older_masked(session, movie_id, run_id)
        if evaluation_id is not None:
            async with sessions() as session:
                row = await evaluation.record_run(session, evaluation_id, movie_id, run_id)
            result["evaluation"] = {"id": evaluation_id, **evaluation.result_line(row)}
        return {**result, "removed_masked_runs": removed}
    finally:
        await engine.dispose()


POSTER_RUN = JobKind(
    "poster_run",
    "gpu",
    handler=poster_run,
    max_attempts=2,
    timeout_s=10 * 60,
    dedupe_key="poster_run:{movie_id}",
)

POSTER_RUN_MASKED = JobKind(
    "poster_run_masked",
    "gpu",
    handler=masked_run,
    max_attempts=2,
    timeout_s=10 * 60,
    dedupe_key="poster_run_masked:{movie_id}",
)


class NoTasteProfileError(Exception):
    """No run may be queued: there is no taste profile to rank posters with."""

    plain_message = True

    def __init__(self) -> None:
        super().__init__(rebuild.NO_PROFILE)


async def require_profile() -> None:
    """Refuse a run while there is no taste profile, before it is queued: the job could only
    fail. Every way to queue a run asks this (the API, the command line, a retry)."""
    if not await asyncio.to_thread(rebuild.profile_exists):
        raise NoTasteProfileError()


async def require_profile_for_runs(session: AsyncSession) -> None:
    """:func:`require_profile` for runs of the product loop, which need no profile while the
    run type is unranked. A blind evaluation's runs always do."""
    if await app_settings.read(session, "run_type") != RUN_UNRANKED:
        await require_profile()


async def check_retry(session: AsyncSession, job_id: int) -> None:
    """:func:`require_profile` for a job about to be retried, when it is a run that needs one."""
    kind = await session.scalar(select(Job.kind).where(Job.id == job_id))
    if kind == POSTER_RUN.name:
        await require_profile_for_runs(session)
    elif kind == POSTER_RUN_MASKED.name:
        await require_profile()


async def enqueue_run(session: AsyncSession, movie_id: int) -> tuple[Job, bool]:
    """Queue a run of one movie; returns the job and whether it is new (one run per movie).
    Raises :class:`NoTasteProfileError`."""
    await require_profile_for_runs(session)
    return await queue.enqueue(session, POSTER_RUN, {"movie_id": movie_id})


@dataclass(frozen=True)
class Pipeline:
    """The movies with a run of the product loop on its way, by id. A movie has at most one."""

    running: frozenset[int]
    queued: frozenset[int]

    @property
    def movies(self) -> frozenset[int]:
        return self.running | self.queued


async def in_pipeline(session: AsyncSession) -> Pipeline:
    """The movies with a run of the product loop queued or running, read at one moment.

    A blind evaluation's masked runs are another kind and never count; a job that has
    finished, however it finished, no longer does.
    """
    rows = await session.execute(
        select(Job.payload["movie_id"].as_integer(), Job.state).where(
            Job.kind == POSTER_RUN.name, Job.state.in_(ACTIVE_STATES)
        )
    )
    found = [(movie_id, state) for movie_id, state in rows if movie_id is not None]
    return Pipeline(
        running=frozenset(movie_id for movie_id, state in found if state == "running"),
        queued=frozenset(movie_id for movie_id, state in found if state == "queued"),
    )


async def movies_being_run(session: AsyncSession) -> set[int]:
    """The movies with a run of the product loop queued or running (:func:`in_pipeline`)."""
    return set((await in_pipeline(session)).movies)


async def enqueue_runs(
    session: AsyncSession,
    movie_ids: Sequence[int],
    *,
    payload: dict[str, Any],
    commit: bool = True,
) -> tuple[Job, list[Job]]:
    """Queue one batch of runs. A movie with a run already active is left out. With ``commit``
    false the caller commits. Raises :class:`NoTasteProfileError`."""
    await require_profile_for_runs(session)
    return await batch.enqueue_batch(
        session,
        [(POSTER_RUN, {"movie_id": movie_id}) for movie_id in movie_ids],
        payload=payload,
        commit=commit,
    )


async def scope_movies(
    session: AsyncSession, scope: runs.Scope, *, limit: int | None = None
) -> list[int]:
    """The movies a scope covers now; ``needs-poster`` leaves out the movies being run."""
    being_run = await movies_being_run(session) if scope == "needs-poster" else ()
    return await runs.scope_movie_ids(session, scope, limit=limit, being_run=being_run)


async def enqueue_scope(
    session: AsyncSession, scope: runs.Scope, *, limit: int | None = None
) -> tuple[Job, list[Job], int]:
    """Queue a batch of runs for the movies a scope covers; returns the batch, its children,
    and how many movies the scope found."""
    movie_ids = await scope_movies(session, scope, limit=limit)
    parent, children = await enqueue_runs(
        session, movie_ids, payload={"scope": scope, "movies": len(movie_ids)}
    )
    return parent, children, len(movie_ids)


EVALUATION_LOCK = int.from_bytes(b"mqev", "big")
"""The transaction lock that queues one evaluation at a time."""


class EvaluationRefusedError(Exception):
    """An evaluation cannot be queued now; the message says why."""

    plain_message = True


class EvaluationMoviesError(EvaluationRefusedError):
    """Movies named cannot be evaluated (unknown, cannot be run, or no active positive
    exemplar): the message counts them, ``movie_ids`` names them."""

    def __init__(self, message: str, movie_ids: Sequence[int]) -> None:
        super().__init__(message)
        self.movie_ids = tuple(movie_ids)


async def enqueue_evaluation(
    session: AsyncSession, movie_ids: Sequence[int] | None = None, *, limit: int | None = None
) -> tuple[Evaluation, Job, list[Job]]:
    """Queue a blind evaluation: one batch of masked runs, and its record; one transaction.

    Every movie a run accepts that has an active positive exemplar, or the movies named
    (each must be such a movie). Refused while another evaluation runs, when there is no
    active profile, or when the profile is not built from the active exemplars (a rebuild is
    due): a masked run leaves out the movie's rows of that profile, and they must be the
    ones its exemplars name.
    """
    await require_profile()
    await session.execute(select(func.pg_advisory_xact_lock(EVALUATION_LOCK)))
    if (other := await evaluation.running(session)) is not None:
        raise EvaluationRefusedError(f"Blind evaluation {other.id} is still running")
    profile = await rebuild.active_profile(session)
    if profile is None:
        raise EvaluationRefusedError("No taste profile exists")
    if profile.revision != await exemplars.revision(session):
        raise EvaluationRefusedError("The taste profile is out of date. Rebuild it first.")
    wanted = list(dict.fromkeys(movie_ids)) if movie_ids is not None else None
    found = await evaluation.evaluable_movie_ids(session, wanted, limit=limit)
    if wanted is not None:
        refused = [movie_id for movie_id in wanted if movie_id not in set(found)]
        if refused:
            raise EvaluationMoviesError(f"Movies that cannot be evaluated: {len(refused)}", refused)
    if not found:
        raise EvaluationRefusedError("No movie can be evaluated")
    # Each movie's text policy as the evaluation begins, so settings changed while it runs
    # cannot mix into it.
    engine = await engine_settings.evaluation_payload(session, list(found))
    # Which poster sources its runs ask besides TMDB, fixed for the whole evaluation.
    engine["sources"] = await poster_sources.switches(session)
    # What its runs will rank with: the active residual only when it is bound to the active
    # profile and to these values' weights (changed weights leave it dormant).
    ranks_with = await residuals.ranking(session, engine)
    row = Evaluation(
        engine=engine,
        profile_id=profile.id,
        profile_sha256=profile.sha256,
        residual_id=ranks_with.id if ranks_with is not None else None,
        scorer="residual" if ranks_with is not None else "weighted",
        movies=len(found),
        queued=0,
    )
    session.add(row)
    await session.flush()
    parent, children = await batch.enqueue_batch(
        session,
        [
            (POSTER_RUN_MASKED, {"movie_id": movie_id, "evaluation_id": row.id})
            for movie_id in found
        ],
        payload={"evaluation_id": row.id, "movies": len(found)},
        commit=False,
    )
    row.job_id = parent.id
    row.queued = len(children)
    await session.commit()
    logger.info(
        "EVAL | evaluation %d queued: %d of %d movies (batch %d)",
        row.id,
        len(children),
        len(found),
        parent.id,
    )
    return row, parent, children
