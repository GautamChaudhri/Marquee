"""The ``poster_deploy`` and ``poster_restore`` jobs: writes to a movie folder.

Both are class ``media_write``, so two writes never run at once. Both go through
:func:`marquee.artwork.deploy.write_poster`. Payloads carry the movie's id; the handlers
check it against the database.

**The newest write request for a movie wins, and the owner's beats the policy's.** A deploy
or a restore is always queued, except a request identical to the movie's newest write job
while that job is still queued, which is returned instead (:func:`add_write`). When a write
job starts, first attempt or retry, it succeeds as ``skipped: superseded by job N`` and
writes nothing when another write job of the same movie wins over it (:func:`newer_write`):

- over an owner's job (every restore, and a deploy the owner asked for): a newer owner's
  job that is queued, running, or succeeded;
- over a policy deploy: any newer write job that is queued, running, or succeeded, and any
  owner's job, whatever its id, that is queued or running, or that succeeded after the
  policy deploy was queued. A policy deploy queued after the owner's write had finished
  (a later run's) still deploys under the policy.

A job that already renamed its file into place (it kept an intent) records that write
first, so the folder never holds a poster no row describes; the winner then writes over it.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from pathlib import Path
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee.artwork import backup, deploy, recovery
from marquee.artwork.runs import WRITE_LOCK_CLASS
from marquee.cancellation import JobCancelledError
from marquee.config import settings
from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import (
    ARTWORK_POSTER,
    ORIGIN_LIBRARY,
    ORIGIN_MARQUEE,
    Artwork,
    Deployment,
    Job,
    Movie,
    PosterRun,
    PreferenceEvent,
    RunCandidate,
)
from marquee.db.models.deployment import INITIATED_BY_OWNER, INITIATED_BY_POLICY, INITIATORS
from marquee.db.models.run import RUN_COMPLETED
from marquee.fs.paths import PathMappingError
from marquee.integrations.sources.candidate import SourceRef
from marquee.jobs import queue
from marquee.jobs.registry import JobContext, JobError, JobKind, PermanentJobError
from marquee.jobs.store import FRESH
from marquee.library import app_settings, library_folders, proxy_settings

POSTER_RESTORE_KIND = "poster_restore"
POSTER_RECOVERY_KIND = "poster_recovery"
WRITE_KINDS = ("poster_deploy", POSTER_RESTORE_KIND)
LOOK_LIMIT_S = 5.0
"""How long looking at a movie's folder may take before a write is queued."""
SUPERSEDING_STATES = ("queued", "running", "succeeded")
"""With the movie's id, the transaction lock that queues one write request of a movie at a
time (the two-key advisory lock space, apart from the worker's and the sync's keys)."""


class WriteRefusedError(ValueError):
    """A deploy or restore cannot be queued; the message says why."""


def _int(payload: dict[str, Any], name: str) -> int:
    value = payload.get(name)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise PermanentJobError(f"the payload needs {name}")
    return value


# ── What may be deployed ──────────────────────────────────────────────────


async def _candidate(
    session: AsyncSession, candidate_id: int
) -> tuple[RunCandidate, PosterRun, Movie]:
    candidate = await session.get(RunCandidate, candidate_id)
    if candidate is None:
        raise WriteRefusedError(f"no candidate {candidate_id}")
    run = await session.get(PosterRun, candidate.run_id)
    assert run is not None
    movie = await session.get(Movie, run.movie_id)
    assert movie is not None
    if run.masked:
        raise WriteRefusedError(
            f"run {run.id} is a masked run of a blind evaluation; nothing is deployed from it"
        )
    if run.state != RUN_COMPLETED:
        raise WriteRefusedError(f"run {run.id} is {run.state}; only a completed run's candidate")
    if candidate.sha256 is None:
        raise WriteRefusedError(
            f"candidate {candidate_id} ({candidate.source_file}) was never downloaded"
        )
    if not movie.is_present or not movie.has_file:
        raise WriteRefusedError(f"movie {movie.id} ({movie.title}) has no folder to write to")
    return candidate, run, movie


def policy_owns(row: Artwork | None, newest: Deployment | None, sha256: str) -> bool:
    """Whether the poster ``sha256`` in a movie's folder is the file the deploy policy itself
    put there last: the movie's newest deployment was the policy's and wrote exactly these
    bytes, and the poster row still describes them as Marquee's.

    Anything else is the owner's: their own file, a poster they chose (an owner's deploy),
    one they put back (a restore), or one they replaced by hand. A policy deploy that found
    the owner's own file already in place wrote nothing, and its row keeps the owner's
    origin, so that file stays the owner's too.
    """
    return (
        newest is not None
        and newest.initiated_by == INITIATED_BY_POLICY
        and newest.new_sha256 == sha256
        and row is not None
        and row.origin == ORIGIN_MARQUEE
        and row.sha256 == sha256
    )


def missing_guard(
    current: deploy.OnDisk | None, row: Artwork | None, newest: Deployment | None
) -> str | None:
    """``DEPLOY_POLICY=missing``, checked on the folder itself just before the write: the
    policy writes only into a folder with no poster, or over the file it deployed itself."""
    if current is None or policy_owns(row, newest, current.sha256):
        return None
    return (
        "DEPLOY_POLICY is missing and the poster in the folder is not Marquee's to replace: "
        "the policy did not put it there"
    )


def _staged_path(job_id: int) -> Path:
    """Where a deploy keeps the original it fetched (a JPEG, PNG, or WebP) until its write is
    recorded, so every attempt writes from the same bytes."""
    return settings.deploy_staging_dir / f"{job_id}.original"


def _keep_staged(job_id: int, data: bytes) -> None:
    folder = settings.deploy_staging_dir
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / f".{job_id}.part"
    temporary.write_bytes(data)
    os.replace(temporary, _staged_path(job_id))


def _staged(job_id: int) -> bytes | None:
    path = _staged_path(job_id)
    if not path.is_file():
        return None
    data = path.read_bytes()
    try:
        deploy.validate_original(data)
    except deploy.NotAJpegError:
        path.unlink(missing_ok=True)
        return None
    return data


async def _own_write(sessions: async_sessionmaker[AsyncSession], job_id: int) -> Deployment | None:
    """The deployments row this job already wrote, if an earlier attempt got that far."""
    async with sessions() as session:
        own = await session.scalar(select(Deployment).where(Deployment.job_id == job_id))
        await session.commit()
    return own


def source_of(candidate: RunCandidate) -> SourceRef:
    """A stored candidate's source, as the deploy fetches and records it."""
    return SourceRef(
        source_file=candidate.source_file,
        provider=candidate.provider,
        provider_ref=candidate.provider_ref,
        provider_meta=dict(candidate.provider_meta or {}),
    )


async def _original(
    job_id: int, source: SourceRef, sessions: async_sessionmaker[AsyncSession]
) -> bytes:
    """The original this job deploys from: fetched once (through the outbound proxy saved
    now), then the same bytes on every attempt."""
    data = await asyncio.to_thread(_staged, job_id)
    if data is None:
        async with sessions() as session:
            proxy = await proxy_settings.current(session)
            await session.commit()
        data = await deploy.fetch_original(source, proxy=proxy)
        await asyncio.to_thread(_keep_staged, job_id, data)
    return data


# ── The newest request wins ───────────────────────────────────────────────


def _of_movie(movie_id: int) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    """The conditions that pick the write jobs of one movie."""
    return Job.kind.in_(WRITE_KINDS), Job.payload["movie_id"].as_integer() == movie_id


def _by_owner() -> ColumnElement[bool]:
    """A write job the owner asked for: every restore, and a deploy not queued by the policy."""
    return or_(
        Job.kind == POSTER_RESTORE_KIND,
        Job.payload["initiated_by"].as_string() == INITIATED_BY_OWNER,
    )


async def newer_write(
    session: AsyncSession, job_id: int, movie_id: int, initiated_by: str = INITIATED_BY_OWNER
) -> int | None:
    """The newest write job of the movie that wins over this one (see the module's
    docstring), or ``None`` when there is none and this job goes ahead."""
    newer = and_(Job.id > job_id, Job.state.in_(SUPERSEDING_STATES))
    if initiated_by == INITIATED_BY_POLICY:
        queued_at = select(Job.created_at).where(Job.id == job_id).scalar_subquery()
        overlapping = or_(
            Job.state.in_(("queued", "running")),
            and_(Job.state == "succeeded", Job.finished_at >= queued_at),
        )
        wins = or_(newer, and_(_by_owner(), Job.id != job_id, overlapping))
    else:
        wins = and_(newer, _by_owner())
    return await session.scalar(
        select(Job.id).where(*_of_movie(movie_id), wins).order_by(Job.id.desc()).limit(1)
    )


async def _superseded(
    sessions: async_sessionmaker[AsyncSession],
    job_id: int,
    movie: Movie,
    initiated_by: str = INITIATED_BY_OWNER,
) -> dict[str, Any] | None:
    """The result of a write job that steps aside for a newer one, or ``None`` to go ahead.

    A job whose earlier attempt already renamed its file into place goes ahead and records
    that write rather than leave the folder holding a poster no row describes.
    """
    if await deploy.in_place(sessions, job_id, movie):
        return None
    async with sessions() as session:
        newer = await newer_write(session, job_id, movie.id, initiated_by)
        await session.commit()
    if newer is None:
        return None
    await asyncio.to_thread(_forget, job_id)
    return {
        "movie_id": movie.id,
        "skipped": f"superseded by job {newer}",
        "superseded_by": newer,
    }


def _forget(job_id: int) -> None:
    """Remove what a write job that will write nothing kept. Blocking."""
    with contextlib.suppress(OSError):
        _staged_path(job_id).unlink(missing_ok=True)
    deploy.remove_intent(job_id)


# ── A choice that was undone ──────────────────────────────────────────────

UNDONE = "The choice was undone; nothing was written."


async def _lock_writes(session: AsyncSession, movie_id: int) -> None:
    await session.execute(select(func.pg_advisory_xact_lock(WRITE_LOCK_CLASS, movie_id)))


async def _stop_if_undone(session: AsyncSession, movie_id: int, event_id: int | None) -> None:
    """Raise :class:`~marquee.cancellation.JobCancelledError` when the answer that asked for
    this write was revoked. It takes the movie's write lock first, which an undo takes too
    (:func:`cancel_undone`) and holds until it is committed: whichever comes first, the file
    changes only for an answer that still stands."""
    if event_id is None:
        return
    await _lock_writes(session, movie_id)
    revoked = await session.scalar(
        select(PreferenceEvent.id).where(PreferenceEvent.revokes_event_id == event_id)
    )
    if revoked is not None:
        raise JobCancelledError(UNDONE)


async def cancel_undone(session: AsyncSession, movie_id: int, event_id: int) -> None:
    """Cancel the write a revoked answer asked for, in the caller's transaction (which holds
    the revoke and is not committed here). A write waiting for its turn or for a retry is
    cancelled now, unless its file is in the folder already and only the record is missing.
    One that runs finds the answer revoked before it changes the folder
    (:func:`_stop_if_undone`)."""
    await _lock_writes(session, movie_id)
    waiting = await session.scalar(
        select(Job)
        .where(
            Job.kind == POSTER_DEPLOY.name,
            Job.state == "queued",
            Job.payload["event_id"].as_integer() == event_id,
        )
        .order_by(Job.id.desc())
        .limit(1),
        execution_options=FRESH,
    )
    if waiting is None:
        return
    # A kept intent may mean a file already in place: the job itself looks, and either
    # records that write or stops.
    if await asyncio.to_thread(deploy.intent_path(waiting.id).exists):
        return
    if await queue.cancel_queued(session, waiting.id, UNDONE):
        await asyncio.to_thread(_forget, waiting.id)


async def poster_deploy(ctx: JobContext) -> dict[str, Any]:
    candidate_id = _int(ctx.payload, "candidate_id")
    movie_id = _int(ctx.payload, "movie_id")
    initiated_by = ctx.payload.get("initiated_by")
    if initiated_by not in INITIATORS:
        raise PermanentJobError(f"the payload's initiated_by must be one of {INITIATORS}")
    event_id = ctx.payload.get("event_id")
    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            try:
                candidate, run, movie = await _candidate(session, candidate_id)
            except WriteRefusedError as exc:
                raise PermanentJobError(str(exc)) from exc
            await session.commit()
        if movie.id != movie_id:
            raise PermanentJobError(f"candidate {candidate_id} is not movie {movie_id}'s")

        async def still_wanted(session: AsyncSession) -> None:
            await _stop_if_undone(session, movie.id, event_id)

        if await _own_write(sessions, ctx.job_id) is None:
            if skipped := await _superseded(sessions, ctx.job_id, movie, initiated_by):
                return skipped
            if not await deploy.in_place(sessions, ctx.job_id, movie):
                async with sessions() as session:
                    await still_wanted(session)
        guard = None
        if initiated_by == INITIATED_BY_POLICY:
            if not candidate.is_pick:
                raise PermanentJobError("a deploy the policy queued accepts only the run's pick")
            async with sessions() as session:
                policy = await app_settings.read(session, "deploy_policy")
                await session.commit()
            if policy == "off":
                return {
                    "skipped": True,
                    "note": "the deploy policy is off now",
                    "movie_id": movie.id,
                }
            guard = missing_guard if policy == "missing" else None
        base = {"movie_id": movie.id, "run_id": run.id, "candidate_id": candidate.id}
        try:
            done = await deploy.already_deployed(sessions, movie, candidate.id)
            if done is not None:
                result = deploy.recorded(
                    done, "already_deployed", "the poster was already deployed"
                )
                return {**base, "skipped": False, **result.to_dict()}
            source = source_of(candidate)
            original = await _original(ctx.job_id, source, sessions)
            data = await asyncio.to_thread(deploy.deploy_bytes, original)
            result = await deploy.write_poster(
                sessions,
                deploy.Write(
                    movie=movie,
                    new=data,
                    original=original,
                    source=source,
                    new_origin=ORIGIN_MARQUEE,
                    action="deploy",
                    initiated_by=initiated_by,
                    job_id=ctx.job_id,
                    run_id=run.id,
                    candidate_id=candidate.id,
                    source_file=candidate.source_file,
                ),
                guard=guard,
                proceed=still_wanted,
            )
        except JobCancelledError:
            await asyncio.to_thread(_forget, ctx.job_id)
            raise
        except (deploy.NotAJpegError, deploy.RefusedTargetError, PathMappingError) as exc:
            # No retry can change these; a read-back mismatch or an I/O error still retries.
            raise PermanentJobError(str(exc)) from exc
        with contextlib.suppress(OSError):
            _staged_path(ctx.job_id).unlink(missing_ok=True)
        return {**base, "skipped": result.outcome == "skipped", **result.to_dict()}
    finally:
        await engine.dispose()


async def poster_restore(ctx: JobContext) -> dict[str, Any]:
    deployment_id = _int(ctx.payload, "deployment_id")
    movie_id = _int(ctx.payload, "movie_id")
    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            undone = await session.get(Deployment, deployment_id)
            if undone is None:
                raise PermanentJobError(f"no deployment {deployment_id}")
            movie = await session.get(Movie, undone.movie_id)
            assert movie is not None
            own = await session.scalar(select(Deployment).where(Deployment.job_id == ctx.job_id))
            name = await deploy.current_name(session, movie)
            await session.commit()
        if movie.id != movie_id:
            raise PermanentJobError(f"deployment {deployment_id} is not movie {movie_id}'s")
        base = {"movie_id": movie.id, "restores_deployment_id": deployment_id}
        if own is not None:
            result = deploy.recorded(own, "already_recorded", "this job already made its write")
            return {**base, **result.to_dict()}
        if (refusal := deploy.restore_refusal(undone, name)) is not None:
            raise PermanentJobError(refusal)
        if skipped := await _superseded(sessions, ctx.job_id, movie):
            return {**skipped, "restores_deployment_id": deployment_id}
        data: bytes | None = None
        if undone.previous_sha256 is not None:
            if undone.backup_file is None:
                raise PermanentJobError(f"deployment {deployment_id} recorded no backup")
            data = await asyncio.to_thread(
                backup.verify, undone.backup_file, undone.previous_sha256
            )
        result = await deploy.write_poster(
            sessions,
            deploy.Write(
                movie=movie,
                new=data,
                new_origin=undone.previous_origin or ORIGIN_LIBRARY,
                action="restore",
                initiated_by=INITIATED_BY_OWNER,
                job_id=ctx.job_id,
                restores_deployment_id=deployment_id,
            ),
        )
        return {**base, **result.to_dict()}
    except (deploy.RefusedTargetError, PathMappingError) as exc:
        raise PermanentJobError(str(exc)) from exc
    finally:
        await engine.dispose()


POSTER_DEPLOY = JobKind(
    "poster_deploy",
    "media_write",
    handler=poster_deploy,
    max_attempts=3,
    timeout_s=5 * 60,
)
POSTER_RESTORE = JobKind(
    "poster_restore",
    "media_write",
    handler=poster_restore,
    max_attempts=3,
    timeout_s=5 * 60,
)


async def poster_recovery(ctx: JobContext) -> dict[str, Any]:
    """Scan movie folders, backfill missing deployed backups from intact posters on disk,
    and restore any missing Marquee-deployed posters from their backups."""
    engine = create_engine()
    sessions = create_session_factory(engine)
    try:
        report = await recovery.recover_posters(sessions, cancel=ctx.cancel, progress=ctx.progress)
    except recovery.RecoveryPathError as exc:
        raise PermanentJobError(str(exc)) from exc
    except recovery.RecoveryUnavailableError as exc:
        raise JobError(str(exc)) from exc
    finally:
        await engine.dispose()
    return report.to_result()


POSTER_RECOVERY = JobKind(
    POSTER_RECOVERY_KIND,
    "media_write",
    handler=poster_recovery,
    max_attempts=3,
    timeout_s=30 * 60,
    dedupe_key=POSTER_RECOVERY_KIND,
)


# ── Queueing ──────────────────────────────────────────────────────────────


async def add_write(
    session: AsyncSession, kind: JobKind, payload: dict[str, Any]
) -> tuple[Job, bool]:
    """Queue a write of ``payload["movie_id"]`` in the caller's transaction; returns the job
    and whether it is new.

    The request is always queued, unless the movie's newest write job is this same request
    (kind and payload) and still queued: that job is returned. Requests for one movie are
    queued one at a time under a transaction lock, so "newest" is well defined.
    """
    movie_id = payload["movie_id"]
    await _lock_writes(session, movie_id)
    newest = await session.scalar(
        select(Job).where(*_of_movie(movie_id)).order_by(Job.id.desc()).limit(1),
        execution_options=FRESH,
    )
    if (
        newest is not None
        and newest.state == "queued"
        and newest.kind == kind.name
        and newest.payload == payload
    ):
        return newest, False
    return await queue.add_job(session, kind, payload)


async def add_deploy(
    session: AsyncSession,
    candidate_id: int,
    *,
    initiated_by: str = INITIATED_BY_OWNER,
    event_id: int | None = None,
) -> tuple[Job, bool]:
    """Queue a deploy of a candidate in the caller's transaction (not committed); returns the
    job and whether it is new. ``event_id`` names the feedback that asked for it, so each
    act of feedback has a deploy of its own (see :func:`add_write`).
    """
    candidate, _, movie = await _candidate(session, candidate_id)
    if initiated_by == INITIATED_BY_POLICY and not candidate.is_pick:
        raise WriteRefusedError("the policy deploys only a run's pick")
    payload: dict[str, Any] = {
        "candidate_id": candidate.id,
        "initiated_by": initiated_by,
        "movie_id": movie.id,
    }
    if event_id is not None:
        payload["event_id"] = event_id
    return await add_write(session, POSTER_DEPLOY, payload)


async def folder_refusal(session: AsyncSession, movie: Movie) -> str | None:
    """Why the owner's poster cannot be written in the movie's folder now, or ``None``.
    Looks only, off the event loop and time-boxed: a share that does not answer in time is
    left to the write itself."""
    mapper = await library_folders.mapper_or_none(session)
    if mapper is None:
        return None
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(deploy.folder_blocker, mapper, movie), LOOK_LIMIT_S
        )
    except (TimeoutError, OSError):
        return None


async def _refuse_unwritable(session: AsyncSession, movie: Movie) -> None:
    if (refusal := await folder_refusal(session, movie)) is not None:
        raise WriteRefusedError(refusal)


async def enqueue_deploy(
    session: AsyncSession, candidate_id: int, *, initiated_by: str = INITIATED_BY_OWNER
) -> tuple[Job, bool]:
    """Queue a deploy of a candidate, and commit; returns the job and whether it is new. The
    owner's is refused while the movie's folder cannot be written."""
    if initiated_by == INITIATED_BY_OWNER:
        _candidate_row, _run, movie = await _candidate(session, candidate_id)
        await _refuse_unwritable(session, movie)
    job, created = await add_deploy(session, candidate_id, initiated_by=initiated_by)
    await session.commit()
    return job, created


async def enqueue_restore(session: AsyncSession, deployment_id: int) -> tuple[Job, bool]:
    """Queue a restore of any deployment of a movie, and commit: it puts back what was in
    the folder before that deployment. Refused when that deployment wrote a file under
    another name than the movie's poster has now (:func:`deploy.restore_refusal`)."""
    undone = await session.get(Deployment, deployment_id)
    if undone is None:
        raise WriteRefusedError(f"no deployment {deployment_id}")
    movie = await session.get(Movie, undone.movie_id)
    assert movie is not None
    try:
        refusal = deploy.restore_refusal(undone, await deploy.current_name(session, movie))
    except deploy.RefusedTargetError as exc:
        raise WriteRefusedError(str(exc)) from exc
    if refusal is not None:
        raise WriteRefusedError(refusal)
    await _refuse_unwritable(session, movie)
    job, created = await add_write(
        session, POSTER_RESTORE, {"deployment_id": deployment_id, "movie_id": movie.id}
    )
    await session.commit()
    return job, created


async def queue_policy_deploy(
    session: AsyncSession, movie_id: int, pick_id: int
) -> dict[str, Any] | None:
    """After a run completes with a pick: queue the deploy the deploy policy calls for.

    ``off`` queues nothing; ``missing`` only when the movie has no poster or its poster is
    the one the policy itself deployed last (:func:`policy_owns`), never one the owner
    chose; ``all`` whatever is there. Returns what was done, or ``None`` for ``off``. The
    write checks ``missing`` again on the folder itself.
    """
    policy = await app_settings.read(session, "deploy_policy")
    if policy == "off":
        return None
    if policy == "missing":
        row = await session.scalar(
            select(Artwork).where(
                Artwork.movie_id == movie_id, Artwork.artwork_kind == ARTWORK_POSTER
            )
        )
        if row is not None and not policy_owns(
            row, await deploy.newest_deployment(session, movie_id), row.sha256
        ):
            await session.commit()
            return {
                "policy": policy,
                "queued": False,
                "note": "the poster is not one the policy deployed",
            }
    job, created = await enqueue_deploy(session, pick_id, initiated_by=INITIATED_BY_POLICY)
    return {"policy": policy, "queued": created, "job_id": job.id}
