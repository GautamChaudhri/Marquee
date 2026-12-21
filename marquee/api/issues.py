"""What ``GET /api/worker`` answers: the worker's state, its GPU, the running jobs, and the
open issues.

An issue clears itself when its cause is gone, except a failed job, which the owner may
also dismiss. The issues are: developer mode switched on, library folders that are not set, a connection that is not set
or fails its check (fanart.tv and Mediux, optional poster sources, only when switched on and
failing; never Offline), a failed job that still counts (:func:`marquee.jobs.queries.counts_as_issue`), a job waiting for a
retry, a failed row in the newest finished health check, and an overdue database backup.

Every page's top bar asks this every 15 seconds, so it is a handful of queries. The backup
check lists the dumps folder; that is kept for a minute, as ``/api/system`` keeps its
folder sizes.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from marquee.api import health_check
from marquee.api.job_items import job_items
from marquee.api.schemas.jobs import WorkerInfo, WorkerIssue
from marquee.api.system import backups_info
from marquee.db.models.connection import (
    KIND_FANART,
    KINDS,
    STATUS_ERROR,
    STATUS_KEY_REFUSED,
    STATUS_UNREACHABLE,
)
from marquee.jobs import queries
from marquee.library import app_settings, connections, library_folders, notifications

MAX_ISSUES = 20
BACKUP_TTL_S = 60.0
_FAILING = (STATUS_UNREACHABLE, STATUS_KEY_REFUSED, STATUS_ERROR)


@dataclass
class BackupCache:
    """Whether the scheduled backup is overdue, and its newest dump's time, kept a minute."""

    ttl_s: float = BACKUP_TTL_S
    clock: Callable[[], float] = time.monotonic
    _kept: tuple[float, bool, datetime | None] | None = field(default=None, repr=False)

    async def get(self, session: AsyncSession) -> tuple[bool, datetime | None]:
        if self._kept is not None and self.clock() - self._kept[0] < self.ttl_s:
            return self._kept[1], self._kept[2]
        info = await backups_info(session)
        self._kept = (self.clock(), info.stale, info.newest_at)
        return info.stale, info.newest_at

    def drop(self) -> None:
        self._kept = None


backup_cache = BackupCache()


async def connection_issues(session: AsyncSession) -> list[WorkerIssue]:
    """A kind with no row is not set; a row whose key cannot be read, or whose last check
    failed, needs attention. A row never checked is not an issue. Reads the database only."""
    found: list[WorkerIssue] = []
    switches = await app_settings.read_all(session)
    for kind in KINDS:
        if kind == KIND_FANART and not switches["provider_fanart_enabled"]:
            continue
        rows = await connections.rows_of(session, kind)
        status: str | None
        if not rows:
            # fanart.tv is optional: without its key a run simply does not ask it.
            status = None if kind == KIND_FANART else "not_set"
        elif not connections.readable(rows[0]):
            status = "key_unreadable"
        else:
            status = rows[0].status if rows[0].status in _FAILING else None
        if status is not None:
            found.append(
                WorkerIssue(
                    kind="connection",
                    connection_kind=kind,  # type: ignore[arg-type]
                    connection_status=status,  # type: ignore[arg-type]
                )
            )
    if switches["provider_mediux_enabled"]:
        check = await notifications.last_check(session, "mediux")
        if check["status"] in _FAILING:
            found.append(
                WorkerIssue(
                    kind="connection",
                    connection_kind="mediux",
                    connection_status=check["status"],
                )
            )
    return found


async def developer_mode_issue(session: AsyncSession) -> WorkerIssue | None:
    """Developer mode is on: the API needs no credential (the General tab turns it off)."""
    on = await app_settings.read(session, "developer_mode")
    return WorkerIssue(kind="developer_mode") if on else None


async def library_folders_issue(session: AsyncSession) -> WorkerIssue | None:
    """The library folders are not set: no run can be deployed and no sync can read the
    library until they are (the Connections tab). Reads the database only."""
    try:
        folders = await library_folders.resolve(session)
    except ValueError:  # the environment's pairs are wrong; the health check says how
        return None
    return None if folders.is_set else WorkerIssue(kind="library_folders")


async def health_check_issue(session: AsyncSession) -> WorkerIssue | None:
    """The newest health check, once finished, with a failed row. A warning is not one, and
    neither is its Worker row: that row is read live, and the worker's state already says
    when no worker runs."""
    row = await health_check.latest(session)
    if row is None:
        return None
    view = await health_check.view(session, row)
    if view.running:
        return None
    failed = sum(1 for r in view.rows if r.state == "failed" and r.check != "Worker")
    return WorkerIssue(kind="health_check", failed_checks=failed) if failed else None


async def backup_issue(session: AsyncSession) -> WorkerIssue | None:
    stale, newest = await backup_cache.get(session)
    return WorkerIssue(kind="backup", backup_newest_at=newest) if stale else None


async def worker_info(session: AsyncSession) -> WorkerInfo:
    status = await queries.worker_status(session)
    # The running jobs are read once, and the state and the count come from that same list,
    # so the answer never says standby beside a job it lists as running.
    running = await queries.running_jobs(session) if status.running else []
    gpu, gpu_since = None, None
    if status.running:
        row = await queries.gpu_state(session)
        # A row older than this worker was left by one before it: this one starts asleep.
        if row is not None and (status.since is None or row.changed_at >= status.since):
            gpu, gpu_since = ("loaded" if row.loaded else "asleep"), row.changed_at
        else:
            gpu, gpu_since = "asleep", status.since

    issues = await connection_issues(session)
    developer = await developer_mode_issue(session)
    if developer is not None:
        issues.insert(0, developer)
    for one in (
        await library_folders_issue(session),
        await health_check_issue(session),
        await backup_issue(session),
    ):
        if one is not None:
            issues.append(one)
    room = max(MAX_ISSUES - len(issues), 0)
    jobs = await queries.open_job_issues(session, room)
    total = len(issues) + jobs.failed_total + jobs.retrying_total
    failed_items = await job_items(session, jobs.failed)
    retrying_items = await job_items(session, jobs.retrying)
    issues += [WorkerIssue(kind="failed_job", job=item) for item in failed_items]
    issues += [WorkerIssue(kind="retry_waiting", job=item) for item in retrying_items]

    if not status.running:
        state = "offline"
    elif running:
        state = "running"
    else:
        state = "standby"
    return WorkerInfo(
        running=status.running,
        since=status.since,
        queued=status.queued,
        running_jobs=len(running) if status.running else status.running_jobs,
        failed=status.failed,
        state=state,
        gpu=gpu,
        gpu_since=gpu_since,
        issues=issues[:MAX_ISSUES],
        issues_total=total,
        active=await job_items(session, running),
    )
