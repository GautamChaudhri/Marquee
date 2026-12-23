"""The ``health_check`` job: the Settings page's engine checks, judged against the Processor
setting and run in the worker's GPU child (the API process has no GPU in Docker and must not
load models), and whether the
worker can write in each library folder, written into the health check's row when they
end."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import update

from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import HealthCheck
from marquee.jobs.registry import JobContext, JobDataError, JobKind, PermanentJobError
from marquee.library import library_folders, processor

logger = logging.getLogger(__name__)

CHILD_FUNCTION = "marquee.jobs.handlers.gpu:health_check"


def check_id_of(payload: dict[str, Any]) -> int:
    value = payload.get("check_id")
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise JobDataError("the payload needs the health check's check_id")
    return value


async def health_check(ctx: JobContext) -> dict[str, Any]:
    """Write the results to every check still waiting on this job.

    The rows are found by ``gpu_job_id``, not by the payload's ``check_id``: a check started
    while this job was still queued (no worker) is given the same job by its dedupe key, and
    its payload names the first check only.
    """
    check_id = check_id_of(ctx.payload)
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            choice = await processor.choice(session)
            await session.commit()
    finally:
        await engine.dispose()
    rows = await ctx.gpu(CHILD_FUNCTION, {"processor": choice})
    results = rows.get("results") if isinstance(rows, dict) else None
    if not isinstance(results, list):
        raise PermanentJobError("The GPU checks returned no results")
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            # Writability of the library folders is judged here, in the worker, which is
            # the process that writes posters (the API mounts the library read-only).
            results = [*results, await library_folders.health_row(session)]
            await session.execute(
                update(HealthCheck)
                .where(HealthCheck.gpu_job_id == ctx.job_id, HealthCheck.gpu_results.is_(None))
                .values(gpu_results=results, gpu_finished_at=datetime.now(UTC))
            )
            await session.commit()
    finally:
        await engine.dispose()
    failed = sum(1 for row in results if row.get("status") == "FAIL")
    logger.info("HEALTH | check %d: the worker's checks ended, %d failed", check_id, failed)
    return {"check_id": check_id, "checks": len(results), "failed": failed}


HEALTH_CHECK = JobKind(
    "health_check",
    "gpu",
    handler=health_check,
    max_attempts=1,
    timeout_s=5 * 60,
    dedupe_key="health_check",
    needs_usable_processor=False,
)
