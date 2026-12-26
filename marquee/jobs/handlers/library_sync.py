"""The ``library_sync`` job: one Radarr sync, as ``marquee sync`` runs it."""

from __future__ import annotations

from typing import Any

from marquee.db.engine import create_engine, create_session_factory
from marquee.jobs.handlers.poster_run import NoTasteProfileError, enqueue_scope
from marquee.jobs.registry import JobContext, JobError, PermanentJobError
from marquee.library import app_settings, sync
from marquee.taste import jump_start

PAUSED = "Run new movies: Paused during jump start"


async def _run_new_movies() -> bool:
    """The "run new movies" setting, read now from the settings store."""
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            value = bool(await app_settings.read(session, "run_new_movies"))
            await session.commit()
            return value
    finally:
        await engine.dispose()


async def queue_new_movie_runs() -> dict[str, Any] | None:
    """With "run new movies" on, a batch of runs for the movies never run, if there are
    any. The setting is read now, so a change on the Settings page applies to the next
    sync. Paused while jump start is active: it keeps its own number of runs queued, and
    takes a new movie as it takes any other."""
    if not await _run_new_movies():
        return None
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            if (await jump_start.read(session)).active:
                return {"skipped": PAUSED}
            try:
                parent, children, found = await enqueue_scope(session, "never-run")
            except NoTasteProfileError as exc:
                # The sync itself went well; the next one after the profile is built queues
                # these movies.
                return {"skipped": str(exc)}
    finally:
        await engine.dispose()
    return {"batch_id": parent.id, "movies": found, "queued": len(children)}


async def library_sync(ctx: JobContext) -> dict[str, Any]:
    """The sync's report as a dict.

    Another sync holding the lock is a success that says it was skipped. Folders that do
    not map or do not exist are permanent: retrying cannot mount a share or fix a setting.
    A share or Radarr that did not answer in time is an ordinary failure, so the job's
    retries with backoff apply (a share can take a while to answer after the host wakes).
    A sync that ran then queues runs of new movies when "run new movies" is on.
    """
    try:
        report = await sync.sync_from_settings(cancel=ctx.cancel)
    except sync.SyncAlreadyRunningError as exc:
        return {"skipped": True, "reason": str(exc)}
    except sync.SyncUnavailableError as exc:
        raise JobError(str(exc)) from exc
    except sync.SyncPathError as exc:
        raise PermanentJobError(str(exc)) from exc
    result: dict[str, Any] = {"skipped": False, "ok": report.ok, **report.to_dict()}
    result["new_movie_runs"] = await queue_new_movie_runs()
    return result
