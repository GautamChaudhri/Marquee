"""The ``poster_large`` job: large copies of posters a re-sort ranked that have none yet.

A run fetches a large copy of each ranked poster when it completes (``poster_run``). A
re-sort (``marquee.artwork.resort``) happens in a request and may rank posters the run did
not; it queues this job for them. Until it finishes the review page shows the 500 px file.

The job names each poster's source (TMDB, fanart.tv, Mediux) as the run's candidate rows
record it. What the run fetched from fanart.tv and Mediux is gone by then, so every copy is
made from a fresh download.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.artwork import large
from marquee.db.models import Job, RunCandidate
from marquee.integrations.sources.candidate import PROVIDER_TMDB, PROVIDERS, SourceRef
from marquee.jobs.queue import enqueue
from marquee.jobs.registry import JobContext, JobKind, PermanentJobError
from marquee.library import proxy_settings

logger = logging.getLogger(__name__)

POSTER_LARGE_KIND = "poster_large"


def _source(name: str, given: Any) -> SourceRef:
    """One file's source from the payload; a file the payload says nothing about is TMDB's."""
    if given is None:
        return SourceRef(name)
    if not isinstance(given, dict):
        raise PermanentJobError("the payload's poster sources are malformed")
    provider = given.get("provider") or PROVIDER_TMDB
    ref = given.get("provider_ref")
    meta = given.get("provider_meta") or {}
    if provider not in PROVIDERS or not isinstance(ref, str | None) or not isinstance(meta, dict):
        raise PermanentJobError("the payload's poster sources are malformed")
    return SourceRef(name, provider, ref, dict(meta))


def _sources(payload: dict[str, Any]) -> tuple[str, list[SourceRef]]:
    folder = payload.get("run_folder")
    files = payload.get("files")
    named = payload.get("sources") or {}
    if not isinstance(folder, str) or not folder or "/" in folder or folder in {".", ".."}:
        raise PermanentJobError("the payload needs the run folder's name")
    if not isinstance(files, list) or not all(isinstance(name, str) for name in files):
        raise PermanentJobError("the payload needs the files to copy")
    if not isinstance(named, dict):
        raise PermanentJobError("the payload's poster sources are malformed")
    return folder, [_source(name, named.get(name)) for name in files]


async def poster_large(ctx: JobContext) -> dict[str, Any]:
    folder, sources = _sources(ctx.payload)
    proxy = await proxy_settings.resolve_with_own_engine()
    copies = await large.fetch_large(folder, sources, proxy=proxy)
    for source_file, reason in copies.failed.items():
        logger.warning("LARGE | %s: no large copy of %s: %s", folder, source_file, reason)
    return {"saved": len(copies.saved), "failed": len(copies.failed)}


POSTER_LARGE = JobKind(
    POSTER_LARGE_KIND,
    "network",
    handler=poster_large,
    max_attempts=2,
    timeout_s=large.TIME_LIMIT_S + 60,
)


async def enqueue_large(
    session: AsyncSession, run_id: int, run_folder: str, files: list[str]
) -> Job | None:
    """Queue large copies of ``files`` of a run; None when there are none to fetch. The
    payload names each file's source as the run's candidate rows record it (no address and
    no key: :mod:`marquee.integrations.sources.urls` builds the address when the job runs)."""
    if not files:
        return None
    rows = await session.execute(
        select(
            RunCandidate.source_file,
            RunCandidate.provider,
            RunCandidate.provider_ref,
            RunCandidate.provider_meta,
        ).where(RunCandidate.run_id == run_id, RunCandidate.source_file.in_(files))
    )
    sources = {
        name: {"provider": provider, "provider_ref": ref, "provider_meta": dict(meta or {})}
        for name, provider, ref, meta in rows
    }
    job, _new = await enqueue(
        session,
        POSTER_LARGE,
        {"run_id": run_id, "run_folder": run_folder, "files": list(files), "sources": sources},
    )
    return job
