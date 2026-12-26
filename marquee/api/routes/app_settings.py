"""The Settings page's editable settings, schedules, dumps, retention preview, and
thumbnail clear. Needs a credential, unless developer mode is on.

No answer carries a local path, a database URL, or a secret: dumps are named by file name,
and the retention preview gives counts and bytes per rule.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.api import system
from marquee.api.auth import DEVELOPER_MODE_ON
from marquee.api.routes.jobs import job_item
from marquee.api.schemas.jobs import JobItem
from marquee.api.schemas.settings import (
    AppSettingsInfo,
    AppSettingsUpdate,
    AppSettingsValues,
    BackupDump,
    BackupList,
    PosterNameInfo,
    PosterSourcesInfo,
    ProxyPassword,
    ProxyTest,
    ProxyTestResult,
    RetentionPreview,
    RetentionRuleTotal,
    ScheduleState,
    SourceCheck,
    ThumbnailsCleared,
)
from marquee.api.sessions import Session
from marquee.db.models import ARTWORK_POSTER, Artwork, Job, JobSchedule, Movie
from marquee.jobs import jump_start, schedules
from marquee.jobs.registry import default_registry
from marquee.library import api_access, app_settings, notifications, proxy_settings
from marquee.logging import set_level
from marquee.maintenance import dumps, retention, storage

logger = logging.getLogger(__name__)
router = APIRouter(tags=["settings"])


async def _schedule_states(session: AsyncSession, values: dict[str, Any]) -> list[ScheduleState]:
    rows = {
        row.name: row.next_due_at
        for row in await session.scalars(
            select(JobSchedule).where(JobSchedule.name.in_([s.name for s in schedules.SCHEDULES]))
        )
    }
    found = []
    for schedule in schedules.SCHEDULES:
        key = app_settings.INTERVAL_OF_SCHEDULE[schedule.name]
        value = int(values[key])
        newest = await session.scalar(
            select(Job).where(Job.kind == schedule.kind).order_by(Job.id.desc()).limit(1)
        )
        found.append(
            ScheduleState(
                name=schedule.name,  # type: ignore[arg-type]
                setting=key,
                interval=value,
                next_due_at=rows.get(schedule.name) if value > 0 else None,
                last_job=system._maintenance_job(newest),
            )
        )
    return found


async def _info(session: AsyncSession, values: dict[str, Any]) -> AppSettingsInfo:
    password = await proxy_settings.password_state(session)
    # Without a credential while developer mode is on, so not even a secret's end.
    hidden = values["developer_mode"]
    info = AppSettingsInfo(
        values=AppSettingsValues(**{key: values[key] for key in AppSettingsValues.model_fields}),
        schedules=await _schedule_states(session, values),
        api_key_hint="" if hidden else await api_access.hint(session),
        proxy_password=ProxyPassword(set=password.set, hint="" if hidden else password.hint),
    )
    await session.commit()
    return info


@router.get("/settings")
async def get_settings(session: Session) -> AppSettingsInfo:
    """The editable values in effect, and each schedule's interval, next due time, and
    newest job."""
    return await _info(session, await app_settings.read_all(session))


@router.put(
    "/settings",
    responses={
        409: {"description": "Run type is held at unranked by jump start (`jump_start_active`)"},
        422: {"description": "A value is out of bounds"},
    },
)
async def put_settings(
    session: Session, body: AppSettingsUpdate, request: Request
) -> AppSettingsInfo:
    """Save any subset of the values, all or nothing; answers what ``GET`` answers. A
    schedule turned on from off is next due one interval from now. A changed poster file
    name renames nothing: from then on the sync looks for, and a deploy writes, the new
    name. A changed log level applies to this process at once and to the worker by its next
    job. Developer mode applies to this process at once. The proxy applies to the next
    outbound request of every process; its password is never answered. While jump start is
    active, Run type cannot be set to ranked before the taste profile is built; saving it
    after that ends jump start."""
    changes = body.model_dump(exclude_unset=True)
    password = changes.pop("proxy_password", None)
    if changes.get("run_type") is not None:
        await jump_start.before_run_type(session, changes["run_type"])
    try:
        values = await proxy_settings.save(session, changes, password)
    except app_settings.SettingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    if "log_level" in changes and request.app.state.manage_logging:
        set_level(values["log_level"])
    if "developer_mode" in changes:
        was_on = request.app.state.developer_mode.cached
        request.app.state.developer_mode.set(values["developer_mode"])
        if values["developer_mode"] and not was_on:
            logger.warning(DEVELOPER_MODE_ON)
        elif not values["developer_mode"] and was_on:
            logger.info("AUTH | developer mode is off: every /api request needs a credential")
    return await _info(session, values)


async def _sources(session: AsyncSession) -> PosterSourcesInfo:
    values = await app_settings.read_all(session)
    check = await notifications.last_check(session, "mediux")
    await session.commit()
    status = check["status"] if check["status"] in {"connected", "unreachable"} else "error"
    return PosterSourcesInfo(
        fanart_enabled=values["provider_fanart_enabled"],
        mediux_enabled=values["provider_mediux_enabled"],
        mediux=SourceCheck(
            status="unchecked" if check["status"] == "unchecked" else status,
            detail=check["detail"],
            checked_at=check["checked_at"],
        ),
    )


@router.post(
    "/settings/proxy/test",
    responses={422: {"description": "A value is not a proxy's"}},
)
async def test_proxy(session: Session, body: ProxyTest) -> ProxyTestResult:
    """Ask TMDB's configuration through the proxy the form holds (its ignored addresses
    and local bypass aside); saves nothing. Says only what kind of failure it was."""
    try:
        detail = await proxy_settings.try_typed(session, body.model_dump())
    except app_settings.SettingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return ProxyTestResult(ok=detail is None, detail=detail)


@router.get("/settings/poster-sources")
async def poster_sources_info(session: Session) -> PosterSourcesInfo:
    """The two poster-source switches and Mediux's last check (fanart.tv's keys and check
    are on the connections routes). Reads the database only."""
    return await _sources(session)


@router.post("/settings/poster-sources/mediux/check")
async def check_mediux(session: Session) -> PosterSourcesInfo:
    """Ask Mediux's ``GET /config`` now and keep the outcome as its last check."""
    status, detail = await notifications.check_mediux(await proxy_settings.current(session))
    await notifications.connection_checked(session, "mediux", status, detail=detail)
    return await _sources(session)


@router.get("/settings/poster-name")
async def poster_name_info(session: Session) -> PosterNameInfo:
    """One movie's file name for the poster file name's example, and how many posters are
    recorded (what a change of the name leaves under the old one)."""
    example = await session.scalar(
        select(Movie.file_relative_path)
        .where(
            Movie.is_present.is_(True),
            Movie.has_file.is_(True),
            Movie.file_relative_path.is_not(None),
        )
        .order_by(Movie.sort_title, Movie.id)
        .limit(1)
    )
    recorded = await session.scalar(
        select(func.count())
        .select_from(Artwork)
        .join(Movie, Movie.id == Artwork.movie_id)
        .where(Artwork.artwork_kind == ARTWORK_POSTER, Movie.is_present.is_(True))
    )
    await session.commit()
    name = example.replace("\\", "/").rsplit("/", 1)[-1] if example else None
    return PosterNameInfo(example_movie_file=name, posters_recorded=recorded or 0)


@router.post(
    "/schedules/{name}/run",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        200: {"description": "The schedule's job was already queued or running; that job"},
        404: {"description": "No such schedule"},
    },
)
async def run_schedule(session: Session, name: str, response: Response) -> JobItem:
    """Queue a schedule's job now (202), or return the one already queued or running
    (200). The schedule's next due time does not move; it works while the schedule is
    off."""
    schedule = schedules.by_name(name)
    if schedule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown schedule")
    job, created = await schedules.run_now(session, schedule, default_registry())
    if not created:
        response.status_code = status.HTTP_200_OK
    return await job_item(session, job)


@router.get("/backups")
async def list_backups() -> BackupList:
    """Every database dump in the data folder's backups/db, newest first, by file name."""
    found = await asyncio.to_thread(dumps.list_dumps)
    return BackupList(
        dumps=[
            BackupDump(
                name=dump.name,
                kind=dump.kind,
                made_at=dump.made_at,
                size_bytes=dump.size_bytes,
                revision=dump.revision,
            )
            for dump in found
        ]
    )


@router.get(
    "/retention/preview",
    responses={409: {"description": "Retention refuses to run here, and why"}},
)
async def preview_retention(session: Session) -> RetentionPreview:
    """What the next retention pass would delete now, as counts and bytes per rule. It
    deletes nothing."""
    try:
        report = await retention.plan(session)
    except retention.RetentionRefusedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    result = report.to_result()
    return RetentionPreview(
        days=report.days or 0,
        rules=[RetentionRuleTotal(rule=rule, **totals) for rule, totals in report.totals().items()],
        count=result["count"],
        bytes=result["bytes"],
        kept=result["kept"],
    )


@router.post("/storage/thumbnails/clear")
async def clear_thumbnails() -> ThumbnailsCleared:
    """Delete every thumbnail in the data folder's cache/thumbs; each is made again when a
    page asks for it. Answers what went."""
    cleared = await asyncio.to_thread(storage.clear_thumbnails)
    system.storage_cache.drop()
    return ThumbnailsCleared(count=cleared.count, bytes=cleared.bytes)
