"""The ``maintenance`` jobs: the scheduled database dump, and retention."""

from __future__ import annotations

import asyncio
from typing import Any

from marquee.db.engine import create_engine, create_session_factory
from marquee.jobs.registry import JobContext, JobError, JobKind, PermanentJobError
from marquee.library import app_settings
from marquee.maintenance import dumps, retention


def _backup(ctx: JobContext, keep: int) -> dict[str, Any]:
    result = dumps.make_dump("scheduled", cancel=ctx.cancel)
    deleted = dumps.prune(keep, "scheduled")
    kept = sum(dump.kind == "scheduled" for dump in dumps.list_dumps())
    return {**result.to_dict(), "deleted": deleted, "keep": keep, "kept": kept}


async def _keep() -> int:
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            keep = int(await app_settings.read(session, "db_backup_keep"))
            await session.commit()
            return keep
    finally:
        await engine.dispose()


async def db_backup(ctx: JobContext) -> dict[str, Any]:
    """Dump the database, check the dump reads back, then keep the newest scheduled dumps
    as many as the settings say (read now, so a change applies to the next dump). A dump
    asked for by hand (:data:`marquee.jobs.schedules.MANUAL_DUMP`) is a manual one, as ``marquee db backup`` makes:
    never deleted, and nothing else is either. Missing or old client tools are permanent;
    anything else (the database not answering, a full disk) is retried."""
    try:
        if ctx.payload.get("kind") == "manual":
            made = await asyncio.to_thread(dumps.make_dump, "manual", cancel=ctx.cancel)
            return made.to_dict()
        keep = await _keep()
        return await asyncio.to_thread(_backup, ctx, keep)
    except dumps.DumpToolsError as exc:
        raise PermanentJobError(str(exc)) from exc
    except dumps.DumpError as exc:
        raise JobError(str(exc)) from exc


DB_BACKUP = JobKind(
    "db_backup",
    "maintenance",
    handler=db_backup,
    max_attempts=3,
    timeout_s=2 * 60 * 60,
    dedupe_key="db_backup",
)


async def retention_pass(ctx: JobContext) -> dict[str, Any]:
    """Delete what the retention rules say has gone stale; the result holds counts and bytes
    per rule, never a path. A data folder that overlaps a movie root is a permanent refusal."""
    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            report = await retention.run(session)
    except retention.RetentionRefusedError as exc:
        raise PermanentJobError(str(exc)) from exc
    finally:
        await engine.dispose()
    return report.to_result()


RETENTION = JobKind(
    "retention",
    "maintenance",
    handler=retention_pass,
    max_attempts=2,
    timeout_s=30 * 60,
    dedupe_key="retention",
)
