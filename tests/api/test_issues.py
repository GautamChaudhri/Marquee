"""The worker's state, its GPU, and the open issues, as ``GET /api/worker`` answers them."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import psycopg
import pytest
from sqlalchemy import delete, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.api import issues
from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import AppSetting, Connection, HealthCheck, Job, WorkerGpu
from marquee.fs.paths import RootMapping
from marquee.jobs import queries, queue
from marquee.jobs.registry import JobContext, JobKind
from marquee.jobs.store import WORKER_LOCK_KEY
from marquee.library import connections, library_folders

pytestmark = pytest.mark.db


async def _noop(ctx: JobContext) -> None:
    return None


SYNC = JobKind("library_sync", "network", handler=_noop)


@pytest.fixture
def quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """No connection, library folders, health, or backup issue unless a test makes one."""

    async def none(session: AsyncSession) -> list[object]:
        return []

    async def folders_set(session: AsyncSession) -> None:
        return None

    async def no_backup(session: AsyncSession) -> SimpleNamespace:
        return SimpleNamespace(stale=False, newest_at=None)

    monkeypatch.setattr(issues, "connection_issues", none)
    monkeypatch.setattr(issues, "library_folders_issue", folders_set)
    monkeypatch.setattr(issues, "backups_info", no_backup)


@asynccontextmanager
async def _lock(database_url: str) -> AsyncIterator[None]:
    """Hold the worker's lock, as a running worker does."""
    libpq = make_url(database_url).set(drivername="postgresql")
    async with await psycopg.AsyncConnection.connect(
        libpq.render_as_string(hide_password=False), autocommit=True
    ) as holder:
        await holder.execute("SELECT pg_advisory_lock(%s)", [WORKER_LOCK_KEY])
        yield


async def _info(db_engine: AsyncEngine) -> object:
    async with create_session_factory(db_engine)() as session:
        return await issues.worker_info(session)


async def _job(db_engine: AsyncEngine, state: str, **values: object) -> int:
    async with create_session_factory(db_engine)() as session:
        job, _ = await queue.enqueue(session, SYNC, {})
        await session.execute(
            update(Job)
            .where(Job.id == job.id)
            .values(
                **{"state": state, "dedupe_key": None, "finished_at": datetime.now(UTC), **values}
            )
        )
        await session.commit()
        return job.id


async def test_offline_with_no_gpu_and_the_issues_still_listed(
    db_engine: AsyncEngine, quiet: None
) -> None:
    failed = await _job(db_engine, "failed")
    info = await _info(db_engine)
    assert (info.state, info.gpu, info.gpu_since) == ("offline", None, None)
    assert [(i.kind, i.job.id) for i in info.issues] == [("failed_job", failed)]
    assert info.issues_total == 1


async def test_standby_then_running_with_the_gpu_row(
    db_engine: AsyncEngine, database_url: str, quiet: None
) -> None:
    async with create_session_factory(db_engine)() as session:
        session.add(WorkerGpu(id=1, loaded=True, changed_at=datetime.now(UTC) - timedelta(days=1)))
        await session.commit()
    async with _lock(database_url):
        info = await _info(db_engine)
        # The row was left by an earlier worker: this one is asleep since it came.
        assert (info.state, info.gpu, info.gpu_since) == ("standby", "asleep", info.since)
        async with create_session_factory(db_engine)() as session:
            await queue.record_gpu_state(session, True)
        running = await _job(db_engine, "running", finished_at=None)
        await _job(db_engine, "failed")
        info = await _info(db_engine)
        assert (info.state, info.gpu) == ("running", "loaded")
        assert info.gpu_since > info.since
        assert [job.id for job in info.active] == [running]
        # An issue does not hide that something runs.
        assert info.issues_total == 1


async def test_failed_jobs_then_retries_at_most_twenty_with_the_total(
    db_engine: AsyncEngine, quiet: None
) -> None:
    failed = [await _job(db_engine, "failed") for _ in range(19)]
    retrying = [await _job(db_engine, "queued", attempt=1, finished_at=None) for _ in range(3)]
    info = await _info(db_engine)
    assert info.issues_total == 22
    assert len(info.issues) == 20
    assert [i.job.id for i in info.issues[:19]] == failed[::-1]
    assert (info.issues[19].kind, info.issues[19].job.id) == ("retry_waiting", retrying[-1])
    assert info.issues[19].job.attempt == 1
    dismissed = failed[0]
    async with create_session_factory(db_engine)() as session:
        await queue.dismiss(session, dismissed)
    assert dismissed not in [i.job.id for i in (await _info(db_engine)).issues]


async def test_connections_not_set_failing_or_unreadable(
    db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with create_session_factory(db_engine)() as session:
        assert [
            (i.connection_kind, i.connection_status)
            for i in await issues.connection_issues(session)
        ] == [("radarr", "not_set"), ("tmdb", "not_set")]
        now = datetime.now(UTC)
        session.add_all(
            [
                Connection(
                    kind="radarr",
                    name="Radarr",
                    address="http://radarr.invalid",
                    secret=b"x",
                    status="unreachable",
                    checked_at=now,
                ),
                Connection(
                    kind="tmdb", name="TMDB", secret=b"y", status="connected", checked_at=now
                ),
            ]
        )
        await session.commit()
        monkeypatch.setattr(connections, "readable", lambda row: True)
        found = await issues.connection_issues(session)
        assert [(i.connection_kind, i.connection_status) for i in found] == [
            ("radarr", "unreachable")
        ]
        monkeypatch.setattr(connections, "readable", lambda row: row.kind != "tmdb")
        found = await issues.connection_issues(session)
        assert [(i.connection_kind, i.connection_status) for i in found] == [
            ("radarr", "unreachable"),
            ("tmdb", "key_unreadable"),
        ]


async def test_a_finished_health_check_with_a_failed_row(db_engine: AsyncEngine) -> None:
    now = datetime.now(UTC)
    async with create_session_factory(db_engine)() as session:
        assert await issues.health_check_issue(session) is None
        session.add(
            HealthCheck(
                api_results=[
                    {"name": "Python", "status": "PASS"},
                    {"name": "Models", "status": "WARN"},
                    {"name": "Database", "status": "FAIL"},
                    {"name": "Worker", "status": "PASS"},
                ],
                api_finished_at=now,
                gpu_results=[{"name": "CUDA", "status": "FAIL"}],
                gpu_finished_at=now,
            )
        )
        await session.commit()
        found = await issues.health_check_issue(session)
        # The two failures; the warning is not one, nor the Worker row (no worker runs here,
        # so it reads failed live): the worker's own state says that.
        assert found is not None and found.kind == "health_check"
        assert found.failed_checks == 2


async def test_a_health_check_still_running_is_not_an_issue(db_engine: AsyncEngine) -> None:
    async with create_session_factory(db_engine)() as session:
        session.add(HealthCheck(api_results=None))
        await session.commit()
        assert await issues.health_check_issue(session) is None


async def test_an_overdue_backup_is_kept_a_minute(
    db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    newest = datetime(2026, 12, 16, tzinfo=UTC)

    async def stale(session: AsyncSession) -> SimpleNamespace:
        calls.append(1)
        return SimpleNamespace(stale=True, newest_at=newest)

    monkeypatch.setattr(issues, "backups_info", stale)
    clock = [0.0]
    monkeypatch.setattr(issues.backup_cache, "clock", lambda: clock[0])
    async with create_session_factory(db_engine)() as session:
        found = await issues.backup_issue(session)
        assert found is not None and found.backup_newest_at == newest
        await issues.backup_issue(session)
        assert len(calls) == 1
        clock[0] = 61.0
        await issues.backup_issue(session)
        assert len(calls) == 2


async def test_the_state_and_the_count_come_from_the_list_of_running_jobs(
    db_engine: AsyncEngine,
    database_url: str,
    quiet: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A job that starts between two reads must not give standby beside a running job."""
    real = queries.worker_status

    async def counted_before_the_job_started(session: AsyncSession) -> object:
        found = await real(session)
        return replace(found, running_jobs=0)

    monkeypatch.setattr(queries, "worker_status", counted_before_the_job_started)
    async with _lock(database_url):
        running = await _job(db_engine, "running", finished_at=None)
        info = await _info(db_engine)
    assert info.state == "running"
    assert info.running_jobs == 1
    assert [job.id for job in info.active] == [running]


async def test_optional_poster_sources_are_issues_only_when_on_and_failing(
    db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.library import app_settings, notifications

    def kinds(found: list) -> list[tuple[str | None, str | None]]:
        return [
            (i.connection_kind, i.connection_status)
            for i in found
            if i.connection_kind in ("fanart", "mediux")
        ]

    async with create_session_factory(db_engine)() as session:
        # fanart.tv without a key is no issue: a run simply does not ask it.
        assert kinds(await issues.connection_issues(session)) == []
        now = datetime.now(UTC)
        session.add(
            Connection(
                kind="fanart", name="fanart.tv", secret=b"z", status="key_refused", checked_at=now
            )
        )
        await session.commit()
        monkeypatch.setattr(connections, "readable", lambda row: True)
        await notifications.connection_checked(session, "mediux", "unreachable", detail="down")
        assert kinds(await issues.connection_issues(session)) == [
            ("fanart", "key_refused"),
            ("mediux", "unreachable"),
        ]
        await app_settings.save(
            session, {"provider_fanart_enabled": False, "provider_mediux_enabled": False}
        )
        assert kinds(await issues.connection_issues(session)) == []
        await app_settings.save(session, {"provider_mediux_enabled": True})
        await notifications.connection_checked(session, "mediux", "connected")
        assert kinds(await issues.connection_issues(session)) == []


async def test_library_folders_not_set_is_an_issue_until_they_are(
    db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    async with create_session_factory(db_engine)() as session:
        issue = await issues.library_folders_issue(session)
        assert issue is not None and issue.kind == "library_folders"
        (tmp_path / "movies").mkdir()
        await library_folders.save(
            session, [RootMapping(PurePosixPath("/data/movies"), tmp_path / "movies")]
        )
        assert await issues.library_folders_issue(session) is None
        await session.execute(delete(AppSetting).where(AppSetting.key == library_folders.KEY))
        await session.commit()
        # Set by the environment: never an issue here.
        monkeypatch.setattr(settings, "MOVIE_ROOTS", [tmp_path / "movies"])
        assert await issues.library_folders_issue(session) is None
