"""The ``poster_large`` job: large copies of posters a re-sort ranked that have none yet.

A run fetches a large copy of each ranked poster when it completes (``poster_run``). A
re-sort (``marquee.artwork.resort``) happens in a request and may rank posters the run did
not; it queues this job for them. Until it finishes the review page shows the 500 px file.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from marquee.artwork import large
from marquee.db.models import Job
from marquee.jobs.queue import enqueue
from marquee.jobs.registry import JobContext, JobKind, PermanentJobError

logger = logging.getLogger(__name__)

POSTER_LARGE_KIND = "poster_large"


def _files(payload: dict[str, Any]) -> tuple[str, list[str]]:
    folder = payload.get("run_folder")
    files = payload.get("files")
    if not isinstance(folder, str) or not folder or "/" in folder or folder in {".", ".."}:
        raise PermanentJobError("the payload needs the run folder's name")
    if not isinstance(files, list) or not all(isinstance(name, str) for name in files):
        raise PermanentJobError("the payload needs the files to copy")
    return folder, files


async def poster_large(ctx: JobContext) -> dict[str, Any]:
    folder, files = _files(ctx.payload)
    copies = await large.fetch_large(folder, files)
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
    """Queue large copies of ``files`` of a run; None when there are none to fetch."""
    if not files:
        return None
    job, _new = await enqueue(
        session,
        POSTER_LARGE,
        {"run_id": run_id, "run_folder": run_folder, "files": list(files)},
    )
    return job
