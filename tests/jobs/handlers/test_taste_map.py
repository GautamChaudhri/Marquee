"""The taste_map handler against a real PostgreSQL server, with the build in its own real
process: skips, the build, its second run, the prune, a cancel, a timeout, and a process that
dies. Small profiles (under 20 rows) are laid out by PCA, so most builds take a second; the
slow builds stopped on purpose use a large profile and never wait for it to finish."""

from __future__ import annotations

import asyncio
import hashlib
import os
import signal
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import psutil
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee.cancellation import JobCancelledError
from marquee.config import pipeline_settings, settings
from marquee.db import engine as db_engine_module
from marquee.db.engine import create_session_factory
from marquee.db.models import Job
from marquee.jobs import queue
from marquee.jobs.handlers import taste_map as handler
from marquee.jobs.registry import JobContext, JobError, JobKind, PermanentJobError
from marquee.jobs.worker import Worker
from marquee.ml.artifact_codec import unicode_array, unicode_scalar
from marquee.taste import map_file, rebuild

pytestmark = pytest.mark.db
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
MODEL = pipeline_settings.AI_MODEL


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
def _scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, database_url: str) -> Path:
    real = db_engine_module.create_engine
    monkeypatch.setattr(handler, "create_engine", lambda url=None: real(database_url))
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    profile = tmp_path / "data" / "ml" / "taste_profile.clip-vit-b-32.npz"
    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", profile)
    return profile


async def _active(sessions: async_sessionmaker[AsyncSession], rows: int = 8, seed: int = 1) -> str:
    """A profile of ``rows`` liked posters, kept and registered as the active one."""
    rng = np.random.default_rng(seed)
    path = settings.DATA_DIR / "incoming" / f"{seed}-{rows}.npz"
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(
        path,
        embeddings=rng.standard_normal((rows, 512)).astype(np.float32),
        poster_names=unicode_array([f"Movie {i} (2000).png" for i in range(rows)]),
        poster_sha256s=unicode_array([f"{seed:032x}{i:032x}" for i in range(rows)]),
        model_name=unicode_scalar(MODEL),
        calib_feature_names=unicode_array(["darkness"]),
        calib_feature_values=rng.uniform(0, 1, (1, rows)),
    )
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    name = rebuild.keep_copy(path, sha)
    async with sessions() as session:
        await rebuild.register(
            session,
            sha256=sha,
            revision=f"{seed:064x}",
            source="seed",
            positives=rows,
            negatives=0,
            movie_ids=[],
            file_name=name,
        )
        await session.commit()
    return sha


def _context(payload: dict[str, Any], cancel: threading.Event | None = None) -> JobContext:
    progress: list[Any] = []
    return JobContext(
        7, payload, cancel or threading.Event(), lambda *a: progress.append(a), gpu_runner=None
    )


def _map_children() -> list[psutil.Process]:
    """This process's children, without multiprocessing's resource tracker (the first spawn
    starts it, and it stays)."""
    found = []
    for child in psutil.Process().children():
        try:
            if child.is_running() and "resource_tracker" not in " ".join(child.cmdline()):
                found.append(child)
        except psutil.Error:
            continue
    return found


async def _child_started(before: set[int], within: float = 15) -> psutil.Process:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        new = [p for p in _map_children() if p.pid not in before]
        if new:
            return new[0]
        await asyncio.sleep(0.05)
    raise AssertionError("the map's process never started")


def _no_file_left(sha: str) -> None:
    path = map_file.map_path(sha)
    assert not path.exists()
    assert not map_file.temporary_path(path).exists()


async def test_the_map_is_built_in_its_own_process_and_a_second_run_changes_nothing(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    sha = await _active(sessions)
    before = {p.pid for p in _map_children()}

    result = await handler.taste_map(_context({"profile_sha256": sha}))

    assert result["skipped"] is None
    assert (result["rows"], result["method"], result["fallback"]) == (8, "pca", None)
    data = map_file.read(map_file.map_path(sha), model_name=MODEL)
    assert data is not None and data.profile_sha256 == sha and len(data) == 8
    assert {p.pid for p in _map_children()} <= before  # the process is gone
    stamp = map_file.map_path(sha).stat().st_mtime_ns

    again = await handler.taste_map(_context({"profile_sha256": sha}))
    assert again["skipped"] == "Up to date"
    assert map_file.map_path(sha).stat().st_mtime_ns == stamp


async def test_the_build_process_is_born_with_numba_cache_in_the_data_folder(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NUMBA_CACHE_DIR", raising=False)
    sha = await _active(sessions)
    await handler.taste_map(_context({"profile_sha256": sha}))
    assert os.environ["NUMBA_CACHE_DIR"] == str(settings.numba_cache_dir)


async def test_fresh_builds_again_and_never_starts_from_the_previous_map(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    old = await _active(sessions, seed=1)
    await handler.taste_map(_context({"profile_sha256": old}))
    sha = await _active(sessions, seed=2)
    await handler.taste_map(_context({"profile_sha256": sha}))
    first = map_file.read(map_file.map_path(sha), model_name=MODEL)

    result = await handler.taste_map(_context({"profile_sha256": sha, "fresh": True}))

    assert result["skipped"] is None and result["fresh"] is True
    assert result["started_from"] is None
    second = map_file.read(map_file.map_path(sha), model_name=MODEL)
    assert first is not None and second is not None and second.built_at > first.built_at


async def test_a_map_of_another_profile_than_the_active_one_is_superseded(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    sha = await _active(sessions)
    result = await handler.taste_map(_context({"profile_sha256": "c" * 64}))
    assert result["skipped"] == "Replaced by a newer taste profile"
    assert result["active_sha256"] == sha
    assert not map_file.map_path("c" * 64).exists()


async def test_too_few_posters_build_nothing(sessions: async_sessionmaker[AsyncSession]) -> None:
    sha = await _active(sessions, rows=4)
    result = await handler.taste_map(_context({"profile_sha256": sha}))
    assert result["skipped"] == "Too few posters"
    _no_file_left(sha)


async def test_no_active_profile_fails_for_good(sessions: async_sessionmaker[AsyncSession]) -> None:
    with pytest.raises(PermanentJobError, match="^No taste profile exists$"):
        await handler.taste_map(_context({"profile_sha256": "a" * 64}))


@pytest.mark.parametrize(
    "payload", [{}, {"profile_sha256": "nope"}, {"profile_sha256": "a" * 64, "fresh": "yes"}]
)
async def test_a_bad_payload_fails_for_good(payload: dict[str, Any]) -> None:
    with pytest.raises(PermanentJobError):
        await handler.taste_map(_context(payload))


async def test_old_maps_are_pruned_to_the_newest_other(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    folder = settings.taste_map_dir
    folder.mkdir(parents=True)
    for age, letter in enumerate("def"):
        (folder / f"{letter * 64}.npz").write_bytes(b"old")
        when = time.time() - 60 * (age + 1)
        os.utime(folder / f"{letter * 64}.npz", (when, when))
    sha = await _active(sessions)

    result = await handler.taste_map(_context({"profile_sha256": sha}))

    assert result["pruned"] == 2
    assert sorted(p.name for p in folder.iterdir()) == sorted([f"{sha}.npz", f"{'d' * 64}.npz"])


async def test_a_cancelled_build_stops_its_process_and_leaves_no_file(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    sha = await _active(sessions, rows=3000)
    # What a build stopped halfway through its write would leave.
    leftover = map_file.temporary_path(map_file.map_path(sha))
    leftover.parent.mkdir(parents=True, exist_ok=True)
    leftover.write_bytes(b"half a map")
    cancel = threading.Event()
    before = {p.pid for p in _map_children()}

    task = asyncio.create_task(handler.taste_map(_context({"profile_sha256": sha}, cancel)))
    child = await _child_started(before)
    cancel.set()
    with pytest.raises(JobCancelledError):
        await asyncio.wait_for(task, 15)

    assert not child.is_running() or child.status() == psutil.STATUS_ZOMBIE
    _no_file_left(sha)


async def test_a_build_past_its_timeout_stops_its_process_and_leaves_no_file(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    sha = await _active(sessions, rows=3000)
    before = {p.pid for p in _map_children()}

    async def bounded() -> None:
        async with asyncio.timeout(1.0):
            await handler.taste_map(_context({"profile_sha256": sha}))

    with pytest.raises(TimeoutError):
        await bounded()

    assert not [p for p in _map_children() if p.pid not in before]
    _no_file_left(sha)


async def test_a_process_that_dies_fails_the_attempt_and_says_how(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    sha = await _active(sessions, rows=3000)
    before = {p.pid for p in _map_children()}

    task = asyncio.create_task(handler.taste_map(_context({"profile_sha256": sha})))
    child = await _child_started(before)
    os.kill(child.pid, signal.SIGKILL)
    with pytest.raises(JobError, match=r"^The taste map process died \(signal 9, SIGKILL\)"):
        await asyncio.wait_for(task, 15)
    _no_file_left(sha)


async def _ok(ctx: JobContext) -> dict[str, Any]:
    return {"ok": True}


OK = JobKind("ok", "network", handler=_ok)


async def test_the_worker_runs_other_jobs_while_a_map_builds(
    database_url: str, sessions: async_sessionmaker[AsyncSession]
) -> None:
    sha = await _active(sessions, rows=3000)
    async with sessions() as session:
        mapping, _ = await handler.add_map(session, sha)
        await session.commit()
    worker = Worker(
        registry={handler.TASTE_MAP.name: handler.TASTE_MAP, OK.name: OK},
        database_url=database_url,
        schedules=(),
        poll_s=0.2,
        stop_grace_s=5.0,
        gpu_idle_s=60.0,
    )
    running = asyncio.create_task(worker.run())
    try:
        deadline = time.monotonic() + 15
        while (await _state(sessions, mapping.id)) != "running":
            assert time.monotonic() < deadline, "the map job never started"
            await asyncio.sleep(0.05)
        async with sessions() as session:
            other, _ = await queue.enqueue(session, OK)
        while (await _state(sessions, other.id)) != "succeeded":
            assert time.monotonic() < deadline + 10, "the other job never finished"
            await asyncio.sleep(0.05)
        # The other job was claimed and finished while the map was still building.
        assert await _state(sessions, mapping.id) == "running"
        async with sessions() as session:
            await queue.request_cancel(session, mapping.id)
        while (await _state(sessions, mapping.id)) != "cancelled":
            assert time.monotonic() < deadline + 30, "the map job never stopped"
            await asyncio.sleep(0.05)
    finally:
        worker.request_stop()
        await asyncio.wait_for(running, 15)
    _no_file_left(sha)


async def _state(sessions: async_sessionmaker[AsyncSession], job_id: int) -> str:
    async with sessions() as session:
        job = await session.get(Job, job_id)
        assert job is not None
        return job.state
