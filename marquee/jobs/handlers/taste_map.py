"""The ``taste_map`` job: build the taste map of the active profile.

It builds for the active profile only: a payload naming another profile finishes as
skipped (superseded), and so does one whose map is already on disk unless the payload says
``fresh`` (which also means "do not start from the previous map").

The fit runs in a short-lived process of its own, started with the spawn method, never in
the worker's process and never in the GPU child: numba holds the interpreter for many
seconds while it compiles, and a crash inside compiled code must not take the worker down.
The handler waits for it without blocking the worker's loop, checking for a cancel a few
times a second. A cancel or a timeout kills the process and removes anything it left half
written; a process that dies fails the attempt with how it died. Safe to run twice: the
file is written atomically, and a second run finds it and changes nothing.

After writing, it keeps the active profile's map and the newest one other, and deletes the
rest. A taste rebuild queues it once its profile is published.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import multiprocessing
import os
import re
import signal
import time
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from marquee.cancellation import JobCancelledError
from marquee.config import pipeline_settings, settings
from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import Job, TasteProfile
from marquee.jobs import queue
from marquee.jobs.registry import JobContext, JobError, JobKind, PermanentJobError
from marquee.taste import map_file, rebuild
from marquee.taste.map import MIN_ROWS

logger = logging.getLogger(__name__)

POLL_S = 0.2
JOIN_S = 5.0
_SHA = re.compile(r"[0-9a-f]{64}")


class MapProcessDiedError(JobError):
    """The map's process died before it said how the build went."""


def _payload(payload: dict[str, Any]) -> tuple[str, bool]:
    sha = payload.get("profile_sha256")
    fresh = payload.get("fresh", False)
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise PermanentJobError("the payload needs the profile's SHA-256")
    if not isinstance(fresh, bool):
        raise PermanentJobError("the payload's fresh must be true or false")
    return sha, fresh


def _how_it_died(code: int | None) -> str:
    if code is None:
        return "exit code unknown"
    if code < 0:
        with contextlib.suppress(ValueError):
            return f"signal {-code}, {signal.Signals(-code).name}"
        return f"signal {-code}"
    return f"exit code {code}"


def profile_source(active: TasteProfile) -> Path:
    """The file that holds the active profile: its kept copy, or the profile in place. The
    build checks the hash; this only finds a candidate. Blocking."""
    with contextlib.suppress(rebuild.ProfileError):
        kept = rebuild.profile_copy(active.file_name)
        if kept.is_file():
            return kept
    in_place = Path(pipeline_settings.TASTE_PROFILE_PATH)
    if in_place.is_file():
        return in_place
    raise PermanentJobError("the active taste profile's file is missing")


async def run_build(ctx: JobContext, request: map_file.BuildRequest) -> dict[str, Any]:
    """Run :func:`marquee.taste.map_file.build_in_child` in a process of its own and wait for
    it without blocking the loop. A cancel, a timeout, or a crash leaves no partial file."""
    out_path = Path(request.out_path)
    spawn = multiprocessing.get_context("spawn")
    receiver, sender = spawn.Pipe(duplex=False)
    process = spawn.Process(
        target=map_file.build_in_child,
        args=(sender, request),
        name=f"marquee-taste-map-{ctx.job_id}",
        daemon=True,
    )
    finished = False
    if request.numba_cache_dir:
        # The child inherits it from birth, so numba reads it wherever it is first imported
        # (a spawned child imports its parent's main module again). The worker never imports
        # numba itself.
        os.environ["NUMBA_CACHE_DIR"] = request.numba_cache_dir
    try:
        await asyncio.to_thread(process.start)
        sender.close()
        while True:
            if receiver.poll():
                try:
                    message = receiver.recv()
                except EOFError:
                    message = None
                break
            if not process.is_alive():
                # It may have sent its answer just before it exited.
                message = receiver.recv() if receiver.poll() else None
                break
            if ctx.cancel.is_set():
                raise JobCancelledError("Canceled")
            await asyncio.sleep(POLL_S)
        if message is None:
            await asyncio.to_thread(process.join, JOIN_S)
            raise MapProcessDiedError(
                f"the taste map's process died ({_how_it_died(process.exitcode)})"
            )
        if message[0] == "ok":
            finished = True
            return dict(message[1])
        _, text, permanent = message
        raise (PermanentJobError if permanent else JobError)(text)
    finally:
        if process.is_alive():
            process.kill()
        if process.pid is not None:
            await asyncio.shield(asyncio.to_thread(process.join, JOIN_S))
        receiver.close()
        if not finished:
            await asyncio.shield(asyncio.to_thread(map_file.discard_temporary, out_path))


async def taste_map(ctx: JobContext) -> dict[str, Any]:
    sha, fresh = _payload(ctx.payload)
    started = time.perf_counter()
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            active = await rebuild.active_profile(session)
            await session.commit()
    finally:
        await engine.dispose()
    base: dict[str, Any] = {"profile_sha256": sha, "fresh": fresh}
    if active is None:
        raise PermanentJobError("there is no active taste profile to map")
    if active.sha256 != sha:
        return {
            **base,
            "skipped": "Replaced by a newer taste profile",
            "active_sha256": active.sha256,
        }
    model = pipeline_settings.AI_MODEL
    target = map_file.map_path(sha)
    if not fresh and await asyncio.to_thread(map_file.read, target, model_name=model):
        return {**base, "skipped": "Up to date"}
    if active.positives + active.negatives < MIN_ROWS:
        return {**base, "skipped": "Too few posters"}

    source = await asyncio.to_thread(profile_source, active)
    previous = (
        None if fresh else await asyncio.to_thread(map_file.newest_other, sha, model_name=model)
    )
    ctx.progress(None, None, "Laying out the posters")
    facts = await run_build(
        ctx,
        map_file.BuildRequest(
            profile_path=str(source),
            profile_sha256=sha,
            model_name=model,
            out_path=str(target),
            previous_path=str(previous[0]) if previous is not None else None,
            numba_cache_dir=str(settings.numba_cache_dir),
        ),
    )
    if await asyncio.to_thread(map_file.read, target, model_name=model) is None:
        raise JobError("the taste map's process finished but its file does not read")
    pruned = await asyncio.to_thread(map_file.prune, sha)
    logger.info(
        "MAP | profile %s mapped: %d rows by %s in %.1f s",
        sha[:12],
        facts.get("rows", 0),
        facts.get("method"),
        time.perf_counter() - started,
    )
    return {
        **base,
        "skipped": None,
        **facts,
        "pruned": len(pruned),
        "seconds": round(time.perf_counter() - started, 1),
    }


TASTE_MAP = JobKind(
    "taste_map",
    "maintenance",
    handler=taste_map,
    max_attempts=2,
    timeout_s=10 * 60,
    dedupe_key="taste_map:{profile_sha256}",
)


async def add_map(
    session: AsyncSession, profile_sha256: str, *, fresh: bool = False
) -> tuple[Job, bool]:
    """Queue a map build of this profile in the caller's transaction (not committed). One
    already queued or running for the profile is returned instead."""
    return await queue.add_job(
        session, TASTE_MAP, {"profile_sha256": profile_sha256, "fresh": fresh}
    )
