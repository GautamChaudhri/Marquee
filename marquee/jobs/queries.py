"""Read queries over the job tables, for the API, the command line, and the doctor."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, Text, and_, cast, exists, func, not_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from marquee.db.models import Job, JobEvent, Movie, WorkerGpu
from marquee.jobs.registry import BATCH, default_registry
from marquee.jobs.store import WORKER_LOCK_KEY

# The worker's advisory lock, with the start of the connection that holds it. Written with
# psycopg's parameter style for `worker_holds_lock`, and turned into SQLAlchemy's below.
_LOCK_HOLDER_SQL = (
    "SELECT a.backend_start FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
    "WHERE l.locktype = 'advisory' AND l.granted AND l.objsubid = 1 "
    "AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database()) "
    "AND ((l.classid::bigint << 32) | l.objid::bigint) = %(key)s"
)
_LOCK_HOLDER = text(_LOCK_HOLDER_SQL.replace("%(key)s", ":key"))
HEALTH_APPLICATION_NAME = "marquee-health"


@dataclass(frozen=True)
class JobPage:
    total: int
    items: list[Job]


@dataclass(frozen=True)
class WorkerStatus:
    running: bool
    """Whether a worker holds the single-worker lock on this database."""
    since: datetime | None
    queued: int
    running_jobs: int
    failed: int
    """Batch parents are not counted: the worker never runs them."""


def _one_or_many(value: str | Sequence[str] | None) -> list[str]:
    if value is None:
        return []
    return [value] if isinstance(value, str) else list(value)


def _like(text_: str) -> str:
    escaped = text_.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def about_movie_titled(q: str) -> ColumnElement[bool]:
    """Jobs whose payload names a movie whose title contains ``q``, case ignored."""
    titles = select(cast(Movie.id, Text)).where(Movie.title.ilike(_like(q.strip()), escape="\\"))
    return Job.payload["movie_id"].astext.in_(titles)


async def list_jobs(
    session: AsyncSession,
    *,
    state: str | Sequence[str] | None = None,
    kind: str | Sequence[str] | None = None,
    parent_id: int | None = None,
    top_level: bool = False,
    q: str | None = None,
    order: str = "newest",
    page: int = 1,
    page_size: int = 50,
) -> JobPage:
    """One page of jobs, newest first unless ``order`` says otherwise, with the total that
    match.

    ``state`` and ``kind`` may each be several values (any of them). ``top_level`` leaves
    out every job that has a parent; ``q`` keeps the jobs about a movie whose title
    contains it. ``order`` is ``newest`` (by id, descending) or ``oldest`` (ascending).
    """
    if order not in ("newest", "oldest"):
        raise ValueError(f"unknown order {order!r}")
    conditions: list[ColumnElement[bool]] = []
    if states := _one_or_many(state):
        conditions.append(Job.state.in_(states))
    if kinds := _one_or_many(kind):
        conditions.append(Job.kind.in_(kinds))
    if parent_id is not None:
        conditions.append(Job.parent_id == parent_id)
    if top_level:
        conditions.append(Job.parent_id.is_(None))
    if q is not None and q.strip():
        conditions.append(about_movie_titled(q))
    total = await session.scalar(select(func.count()).select_from(Job).where(*conditions))
    rows = await session.scalars(
        select(Job)
        .where(*conditions)
        .order_by(Job.id.asc() if order == "oldest" else Job.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    return JobPage(total=total or 0, items=list(rows))


@dataclass(frozen=True)
class JobSubject:
    """The movie a job is about."""

    movie_id: int
    title: str
    year: int | None


def payload_movie_id(payload: dict[str, Any] | None) -> int | None:
    """The movie a job's payload names (runs, deploys, restores), or ``None``."""
    value = (payload or {}).get("movie_id")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


async def subjects(session: AsyncSession, jobs: Sequence[Job]) -> dict[int, JobSubject]:
    """The movie each job is about, by job id, in one query for all of them. A job whose
    payload names no movie, or a movie that no longer exists, is left out."""
    wanted = {movie_id for job in jobs if (movie_id := payload_movie_id(job.payload))}
    if not wanted:
        return {}
    rows = await session.execute(
        select(Movie.id, Movie.title, Movie.year).where(Movie.id.in_(wanted))
    )
    movies = {row.id: JobSubject(row.id, row.title, row.year) for row in rows}
    found: dict[int, JobSubject] = {}
    for job in jobs:
        movie_id = payload_movie_id(job.payload)
        if movie_id is not None and movie_id in movies:
            found[job.id] = movies[movie_id]
    return found


async def get_job(session: AsyncSession, job_id: int) -> Job | None:
    return await session.get(Job, job_id)


async def job_events(session: AsyncSession, job_id: int) -> list[JobEvent]:
    rows = await session.scalars(
        select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id)
    )
    return list(rows)


async def events_after(session: AsyncSession, after: int, limit: int) -> list[JobEvent]:
    """Events of every job after the event id ``after``, oldest first: a feed to poll."""
    rows = await session.scalars(
        select(JobEvent).where(JobEvent.id > after).order_by(JobEvent.id).limit(limit)
    )
    return list(rows)


async def latest_event_id(session: AsyncSession) -> int:
    """The newest job event id, or 0 when there are none."""
    return int(await session.scalar(select(func.max(JobEvent.id))) or 0)


async def worker_status(session: AsyncSession) -> WorkerStatus:
    since = await session.scalar(_LOCK_HOLDER, {"key": WORKER_LOCK_KEY})
    counts = dict(
        (
            await session.execute(
                select(Job.state, func.count())
                .where(Job.job_class != BATCH, Job.state.in_(("queued", "running", "failed")))
                .group_by(Job.state)
            )
        ).all()
    )
    return WorkerStatus(
        running=since is not None,
        since=since,
        queued=counts.get("queued", 0),
        running_jobs=counts.get("running", 0),
        failed=counts.get("failed", 0),
    )


# ── What the Activity page needs ─────────────────────────────────────────


def known_kinds() -> list[str]:
    """Every kind the registry has; a failed job of any other kind never counts."""
    return sorted(default_registry())


def counts_as_issue(kinds: Collection[str] | None = None) -> ColumnElement[bool]:
    """A failed job still counts as an issue: it was not dismissed, it is not a batch
    parent, its kind is one the registry has, and no job of the same kind (for a kind whose
    payload names a movie, of the same movie) has succeeded since it finished."""
    later = aliased(Job)
    same_movie = or_(
        not_(Job.payload.has_key("movie_id")),
        later.payload["movie_id"] == Job.payload["movie_id"],
    )
    succeeded_since = exists().where(
        later.kind == Job.kind,
        later.state == "succeeded",
        later.finished_at > Job.finished_at,
        same_movie,
    )
    return and_(
        Job.state == "failed",
        Job.job_class != BATCH,
        Job.dismissed_at.is_(None),
        Job.kind.in_(known_kinds() if kinds is None else list(kinds)),
        not_(succeeded_since),
    )


def waiting_for_retry() -> ColumnElement[bool]:
    """A job queued again after an attempt that failed."""
    return and_(Job.state == "queued", Job.attempt > 0, Job.job_class != BATCH)


async def issue_flags(
    session: AsyncSession, jobs: Sequence[Job], kinds: Collection[str] | None = None
) -> set[int]:
    """Which of ``jobs`` count as an issue, in one query for all of them."""
    failed = [job.id for job in jobs if job.state == "failed"]
    if not failed:
        return set()
    rows = await session.scalars(select(Job.id).where(Job.id.in_(failed), counts_as_issue(kinds)))
    return set(rows)


@dataclass(frozen=True)
class ChildCounts:
    """How many children a batch has in each state, and in all."""

    queued: int = 0
    running: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0

    @property
    def total(self) -> int:
        return self.queued + self.running + self.succeeded + self.failed + self.cancelled


async def children_counts(session: AsyncSession, jobs: Sequence[Job]) -> dict[int, ChildCounts]:
    """Each batch parent's children by state, in one query for all of them."""
    parents = [job.id for job in jobs if job.job_class == BATCH]
    if not parents:
        return {}
    rows = await session.execute(
        select(Job.parent_id, Job.state, func.count())
        .where(Job.parent_id.in_(parents))
        .group_by(Job.parent_id, Job.state)
    )
    found: dict[int, dict[str, int]] = {parent: {} for parent in parents}
    for parent_id, state, count in rows:
        found[parent_id][state] = int(count)
    return {parent: ChildCounts(**counts) for parent, counts in found.items()}


@dataclass(frozen=True)
class OpenIssues:
    failed: list[Job]
    """The newest failed jobs that count, at most the limit asked for."""
    failed_total: int
    retrying: list[Job]
    retrying_total: int


async def open_job_issues(
    session: AsyncSession, limit: int, kinds: Collection[str] | None = None
) -> OpenIssues:
    """The failed jobs that count and the jobs waiting for a retry, newest first."""
    failed_total = await session.scalar(
        select(func.count()).select_from(Job).where(counts_as_issue(kinds))
    )
    failed = await session.scalars(
        select(Job).where(counts_as_issue(kinds)).order_by(Job.id.desc()).limit(limit)
    )
    retrying_total = await session.scalar(
        select(func.count()).select_from(Job).where(waiting_for_retry())
    )
    retrying = await session.scalars(
        select(Job).where(waiting_for_retry()).order_by(Job.id.desc()).limit(limit)
    )
    return OpenIssues(
        failed=list(failed),
        failed_total=int(failed_total or 0),
        retrying=list(retrying),
        retrying_total=int(retrying_total or 0),
    )


async def running_jobs(session: AsyncSession) -> list[Job]:
    """The jobs running now, batch parents left out, oldest first."""
    rows = await session.scalars(
        select(Job).where(Job.state == "running", Job.job_class != BATCH).order_by(Job.id)
    )
    return list(rows)


async def gpu_state(session: AsyncSession) -> WorkerGpu | None:
    return await session.get(WorkerGpu, 1, populate_existing=True)


@dataclass(frozen=True)
class DayCount:
    day: date
    jobs: int
    failed: int


@dataclass(frozen=True)
class JobSummary:
    total: int
    active: int
    failed: int
    """Top-level jobs: all of them, queued or running, failed."""
    last_24h_jobs: int
    last_24h_failed: int
    typical_seconds: dict[str, float]
    days: list[DayCount]


TYPICAL_MIN = 5
TYPICAL_NEWEST = 20
SUMMARY_DAYS = 14


async def typical_seconds(session: AsyncSession) -> dict[str, float]:
    """For each kind with at least five succeeded jobs, the median duration of its newest
    twenty. Batch parents are left out."""
    newest = (
        select(
            Job.kind,
            func.extract("epoch", Job.finished_at - Job.started_at).label("seconds"),
            func.row_number()
            .over(partition_by=Job.kind, order_by=Job.finished_at.desc())
            .label("n"),
        )
        .where(
            Job.state == "succeeded",
            Job.job_class != BATCH,
            Job.started_at.is_not(None),
            Job.finished_at.is_not(None),
        )
        .subquery()
    )
    rows = await session.execute(
        select(
            newest.c.kind,
            func.percentile_cont(0.5).within_group(newest.c.seconds.asc()),
        )
        .where(newest.c.n <= TYPICAL_NEWEST)
        .group_by(newest.c.kind)
        .having(func.count() >= TYPICAL_MIN)
    )
    return {kind: round(float(seconds), 3) for kind, seconds in rows}


async def job_summary(session: AsyncSession, tz: str, now: datetime) -> JobSummary:
    """The Activity page's counts. ``tz`` must be an IANA time zone name; the caller checks
    it. Days are local days in ``tz``, the last fourteen ending today."""
    top = Job.parent_id.is_(None)
    chips = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(Job.state.in_(("queued", "running"))),
                func.count().filter(Job.state == "failed"),
            ).where(top)
        )
    ).one()
    not_batch = Job.job_class != BATCH
    day_ago = now - timedelta(hours=24)
    recent = (
        await session.execute(
            select(func.count(), func.count().filter(Job.state == "failed")).where(
                not_batch, Job.created_at > day_ago
            )
        )
    ).one()
    local_day = func.date(func.timezone(tz, Job.created_at))
    today = now.astimezone(ZoneInfo(tz)).date()
    first = today - timedelta(days=SUMMARY_DAYS - 1)
    rows = await session.execute(
        select(local_day, func.count(), func.count().filter(Job.state == "failed"))
        .where(not_batch, local_day >= first, local_day <= today)
        .group_by(local_day)
    )
    by_day = {day: (int(jobs), int(failed)) for day, jobs, failed in rows}
    days = []
    for offset in range(SUMMARY_DAYS):
        day = first + timedelta(days=offset)
        jobs, failed = by_day.get(day, (0, 0))
        days.append(DayCount(day=day, jobs=jobs, failed=failed))
    return JobSummary(
        total=int(chips[0]),
        active=int(chips[1]),
        failed=int(chips[2]),
        last_24h_jobs=int(recent[0]),
        last_24h_failed=int(recent[1]),
        typical_seconds=await typical_seconds(session),
        days=days,
    )


def worker_holds_lock(conninfo: str, *, timeout_s: int = 5) -> bool:
    """Whether a worker holds the queue's lock, asked on a short connection of its own: the
    worker service's health check. Raises ``psycopg.Error`` when the database does not
    answer. ``conninfo`` holds the password: never log it."""
    import psycopg

    with psycopg.connect(
        conninfo, connect_timeout=timeout_s, application_name=HEALTH_APPLICATION_NAME
    ) as conn:
        return conn.execute(_LOCK_HOLDER_SQL, {"key": WORKER_LOCK_KEY}).fetchone() is not None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def job_dict(job: Job) -> dict[str, Any]:
    """A job as plain JSON, for ``marquee jobs ... --json``."""
    return {
        "id": job.id,
        "kind": job.kind,
        "job_class": job.job_class,
        "state": job.state,
        "priority": job.priority,
        "payload": job.payload,
        "result": job.result,
        "error": job.error,
        "progress": job.progress,
        "attempt": job.attempt,
        "max_attempts": job.max_attempts,
        "run_after": _iso(job.run_after),
        "dedupe_key": job.dedupe_key,
        "parent_id": job.parent_id,
        "cancel_requested": job.cancel_requested,
        "created_at": _iso(job.created_at),
        "updated_at": _iso(job.updated_at),
        "started_at": _iso(job.started_at),
        "finished_at": _iso(job.finished_at),
    }
