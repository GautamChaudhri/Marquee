"""The job queue: list, inspect, cancel, and retry jobs, poll their events, queue a sync, and
see whether a worker runs. Every route needs the API key. No route queues an arbitrary kind.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query, Response, status

from marquee.api import issues
from marquee.api.job_items import job_item, job_items
from marquee.api.schemas.jobs import (
    JobChips,
    JobDay,
    JobEventFeed,
    JobEventItem,
    JobEventList,
    JobItem,
    JobLastDay,
    JobList,
    JobState,
    JobSummary,
    WorkerInfo,
)
from marquee.api.sessions import Session
from marquee.jobs import queries, queue
from marquee.jobs.handlers import poster_run
from marquee.jobs.registry import default_registry

router = APIRouter(tags=["jobs"])

__all__ = ["job_item", "job_items", "router"]

_NOT_FOUND = {404: {"description": "No such job"}}
_CONFLICT = {409: {"description": "The job's state does not allow it"}}


def _zone(name: str | None) -> str:
    """An IANA time zone name, or UTC when it is missing or unknown."""
    if not name or len(name) > 64:
        return "UTC"
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return "UTC"
    return name


@router.get("/jobs")
async def list_jobs(
    session: Session,
    state: Annotated[
        list[JobState] | None, Query(description="Any of these states; give it again for more")
    ] = None,
    kind: Annotated[
        list[Annotated[str, Query(max_length=100)]] | None,
        Query(max_length=20, description="Any of these kinds; give it again for more"),
    ] = None,
    parent_id: Annotated[int | None, Query(description="Only the jobs of this batch")] = None,
    top_level: Annotated[bool, Query(description="Leave out every job that has a parent")] = False,
    q: Annotated[
        str | None,
        Query(max_length=200, description="Jobs about a movie whose title contains this"),
    ] = None,
    order: Annotated[
        Literal["newest", "oldest"],
        Query(description="newest: by job id, descending (the default); oldest: ascending"),
    ] = "newest",
    page: Annotated[int, Query(ge=1, description="Page number, from 1")] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> JobList:
    """Jobs, newest first, or oldest first with ``order=oldest`` (a batch's movies in the
    order they run)."""
    result = await queries.list_jobs(
        session,
        state=state,
        kind=kind,
        parent_id=parent_id,
        top_level=top_level,
        q=q,
        order=order,
        page=page,
        page_size=page_size,
    )
    return JobList(
        total=result.total,
        page=page,
        page_size=page_size,
        items=await job_items(session, result.items),
    )


# Declared before /jobs/{job_id}, so "events" is never read as a job id.
@router.get("/jobs/events")
async def job_event_feed(
    session: Session,
    after: Annotated[int, Query(ge=0, description="The last event id already seen")] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    tail: Annotated[
        bool,
        Query(description="Skip past existing events and return only the latest cursor"),
    ] = False,
) -> JobEventFeed:
    """Events of every job after a cursor, oldest first: a feed a page can poll."""
    if tail:
        return JobEventFeed(items=[], next_after=await queries.latest_event_id(session))
    events = await queries.events_after(session, after, limit)
    return JobEventFeed(
        items=[JobEventItem.model_validate(event) for event in events],
        next_after=events[-1].id if events else after,
    )


@router.get("/jobs/summary")
async def job_summary(
    session: Session,
    tz: Annotated[
        str | None, Query(max_length=64, description="An IANA time zone; unknown means UTC")
    ] = None,
) -> JobSummary:
    """The Activity page's counts: the filter chips, the last 24 hours, each kind's typical
    duration, and jobs per local day over the last fourteen days."""
    zone = _zone(tz)
    found = await queries.job_summary(session, zone, datetime.now(UTC))
    return JobSummary(
        tz=zone,
        chips=JobChips(total=found.total, active=found.active, failed=found.failed),
        last_24h=JobLastDay(jobs=found.last_24h_jobs, failed=found.last_24h_failed),
        typical_seconds=found.typical_seconds,
        days=[JobDay(day=d.day, jobs=d.jobs, failed=d.failed) for d in found.days],
    )


@router.get("/jobs/{job_id}", responses=_NOT_FOUND)
async def get_job(session: Session, job_id: int) -> JobItem:
    job = await queries.get_job(session, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job not found")
    return await job_item(session, job)


@router.get("/jobs/{job_id}/events", responses=_NOT_FOUND)
async def get_job_events(session: Session, job_id: int) -> JobEventList:
    """One job's events, oldest first."""
    if await queries.get_job(session, job_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="job not found")
    events = await queries.job_events(session, job_id)
    return JobEventList(items=[JobEventItem.model_validate(event) for event in events])


@router.post("/jobs/{job_id}/cancel", responses={**_NOT_FOUND, **_CONFLICT})
async def cancel_job(session: Session, job_id: int) -> JobItem:
    """Cancel a queued job now, or ask a running one to stop; a batch takes its children."""
    try:
        job = await queue.request_cancel(session, job_id)
    except queue.JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except queue.JobStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return await job_item(session, job)


@router.post("/jobs/{job_id}/retry", responses={**_NOT_FOUND, **_CONFLICT})
async def retry_job(session: Session, job_id: int) -> JobItem:
    """Queue a failed or cancelled job again, as new; its events keep its history."""
    await poster_run.check_retry(session, job_id)
    try:
        job = await queue.retry(session, job_id)
    except queue.JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except queue.JobStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return await job_item(session, job)


@router.post("/jobs/{job_id}/dismiss", responses={**_NOT_FOUND, **_CONFLICT})
async def dismiss_job(session: Session, job_id: int) -> JobItem:
    """Set a failed job aside, so it no longer counts as an issue. Twice is the same as once;
    a retry clears it."""
    try:
        job = await queue.dismiss(session, job_id)
    except queue.JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except queue.JobStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return await job_item(session, job)


@router.post(
    "/sync",
    status_code=status.HTTP_202_ACCEPTED,
    responses={200: {"description": "A sync was already queued or running; that job"}},
)
async def queue_sync(session: Session, response: Response) -> JobItem:
    """Queue a library sync (202), or return the one already queued or running (200)."""
    job, created = await queue.enqueue(session, default_registry()["library_sync"])
    if not created:
        response.status_code = status.HTTP_200_OK
    return await job_item(session, job)


@router.get("/worker")
async def get_worker(session: Session) -> WorkerInfo:
    """The worker's state (running, standby, offline), its GPU process, the running jobs,
    and the open issues; with how many jobs are queued, running, and failed."""
    return await issues.worker_info(session)
