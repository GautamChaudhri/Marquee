"""The Settings page's health check: ``marquee doctor`` in the browser, in two halves.

The checks that touch CUDA (ONNX Runtime, the GPU, the text reader, the kernel cache) run
as a ``health_check`` job in the worker's GPU child; the rest run here in the API process,
off the event loop. Opening the page starts nothing, and one check runs at a time. The
newest few results are kept.

The page never shows a check's own detail, which names folders and addresses: each row has
a plain name and, for a problem, one line written for the page (:data:`PAGE`). The worker's
row always follows the live state, so a kept result never says it is stopped once it runs.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee import doctor
from marquee.db.models import HealthCheck, Job
from marquee.db.models.job import ACTIVE_STATES
from marquee.fs.paths import NOT_SET
from marquee.jobs import queries, queue
from marquee.jobs.handlers.health import HEALTH_CHECK

logger = logging.getLogger(__name__)

KEEP = 10
API_HALF_LIMIT = timedelta(minutes=10)
"""A half the API process started longer ago than this is taken as lost (the API restarted
while it ran), so a new check may start."""

CHILD_NAMES = frozenset({"ONNX Runtime", "GPU", "OCR", "CUDA kernel cache"})
"""The checks that touch CUDA, run in the worker's GPU child."""
GPU_NAMES = CHILD_NAMES | {"Library folders"}
"""The rows the worker's half writes: the GPU child's checks, and the library folders'
writability (judged by the worker, which writes posters)."""

NOT_SET_LINE = "Library folders are not set."

State = Literal["passed", "warning", "failed", "not_checked", "waiting"]
_STATE_OF = {"PASS": "passed", "WARN": "warning", "FAIL": "failed"}

PAGE: dict[str, tuple[str, str]] = {
    "Python": ("Python", "Requires Python 3.12. Reinstall the image or environment."),
    "Settings": ("Settings", "Missing or invalid setting. Run marquee doctor for details."),
    "Developer mode": ("Developer mode", "Developer mode: authentication is off."),
    "Data directory": (
        "Data folder",
        "Data folder is not writable.",
    ),
    "Backups": (
        "Poster backups",
        "Poster backup folder is not writable.",
    ),
    "Core models": ("Model files", "Model file missing. Run marquee models fetch."),
    "Style models": ("Style models", "Style model file missing. Run marquee models fetch."),
    "Model manifest": (
        "Model checksums",
        "Model checksum mismatch. Run marquee models fetch.",
    ),
    "Taste profile": (
        "Taste profile",
        "Taste profile missing or out of date. Run marquee taste seed.",
    ),
    "ONNX Runtime": ("Model inference", "Models are not running on the chosen processor."),
    "GPU": ("GPU", "The Processor setting chooses an NVIDIA GPU the worker cannot see."),
    "OCR": ("Text reader", "Text reader is not running on the chosen processor."),
    "CUDA kernel cache": (
        "CUDA kernel cache",
        "Near driver cache limit. Increase CUDA_CACHE_MAXSIZE to avoid slowdowns.",
    ),
    "Database": (
        "Database",
        "Database unreachable or schema behind. Run marquee db upgrade.",
    ),
    "Backup tools": (
        "Backup tools",
        "pg_dump missing or version mismatch.",
    ),
    "Database dumps": (
        "Database dumps",
        "Newest dump is stale or missing.",
    ),
    "Worker": ("Worker", "Worker stopped; runs, syncs, and backups are paused."),
    "Media roots": (
        "Movie folders",
        "Movie folder unreadable or not writable by worker. Run marquee doctor for details.",
    ),
    "Library folders": (
        "Library folders",
        "Library folder missing or not writable by the worker.",
    ),
    "TMDB": ("TMDB", "TMDB unreachable or token refused."),
    "Radarr": ("Radarr", "Radarr unreachable or API key refused."),
    "Path mapping": (
        "Path mapping",
        "Radarr folders do not map to local paths.",
    ),
}
"""A check's plain name, and the line its row shows when it is a problem."""

_ORDER = {
    name: index
    for index, name in enumerate(
        [
            "Python",
            "Settings",
            "Developer mode",
            "Data directory",
            "Backups",
            "Core models",
            "Style models",
            "Model manifest",
            "Taste profile",
            "ONNX Runtime",
            "GPU",
            "OCR",
            "CUDA kernel cache",
            "Database",
            "Backup tools",
            "Database dumps",
            "Worker",
            "Media roots",
            "Library folders",
            "TMDB",
            "Radarr",
            "Path mapping",
        ]
    )
}
_RANK: dict[str, int] = {"failed": 0, "warning": 1, "not_checked": 2, "waiting": 3, "passed": 4}


@dataclass(frozen=True)
class Row:
    check: str
    name: str
    state: State
    line: str | None


@dataclass(frozen=True)
class View:
    id: int
    started_at: datetime
    finished_at: datetime | None
    running: bool
    rows: list[Row]
    passed: int
    total: int


def _row(check: str, state: State, line: str | None = None) -> Row:
    name, problem = PAGE.get(check, (check, "Run marquee doctor for details."))
    if line is None and state in ("failed", "warning"):
        line = problem
    return Row(check, name, state, line)


def _result_row(result: dict[str, Any]) -> Row:
    """A kept result as a row. The check's own detail is never shown; "not set" is the one
    detail the page names, because it has one fix (the Connections tab)."""
    state = _STATE_OF.get(result.get("status"), "failed")
    line = NOT_SET_LINE if result.get("detail") == NOT_SET and state == "failed" else None
    return _row(result["name"], state, line)


def _api_names() -> list[str]:
    return [name for name in _ORDER if name not in GPU_NAMES]


def _gpu_names() -> list[str]:
    return [name for name in _ORDER if name in GPU_NAMES]


async def _job(session: AsyncSession, job_id: int | None) -> Job | None:
    return await session.get(Job, job_id) if job_id is not None else None


def _running(row: HealthCheck, job: Job | None, now: datetime, worker_running: bool) -> bool:
    """Whether the check still has work coming. A GPU job queued while no worker runs is
    not: the check ends with its API half, and its GPU rows read "Not checked"."""
    api_running = row.api_finished_at is None and now - row.created_at < API_HALF_LIMIT
    gpu_running = (
        worker_running
        and row.gpu_results is None
        and job is not None
        and job.state in ACTIVE_STATES
    )
    return api_running or gpu_running


async def view(session: AsyncSession, row: HealthCheck, now: datetime | None = None) -> View:
    now = now or datetime.now(UTC)
    job = await _job(session, row.gpu_job_id)
    worker = await queries.worker_status(session)
    rows: list[Row] = []
    if row.api_results is None:
        lost = now - row.created_at >= API_HALF_LIMIT
        for check in _api_names():
            rows.append(_row(check, "not_checked" if lost else "waiting"))
    else:
        for result in row.api_results:
            rows.append(_result_row(result))
    if row.gpu_results is not None:
        for result in row.gpu_results:
            rows.append(_result_row(result))
    else:
        line: str | None
        if job is not None and job.state in ACTIVE_STATES and worker.running:
            state: State = "waiting"
            line = f"Job {job.id}"
        elif not worker.running:
            state, line = "not_checked", "Worker stopped"
        elif job is not None and job.state in ("failed", "cancelled"):
            label = "canceled" if job.state == "cancelled" else job.state
            state, line = "not_checked", f"Job {job.id} {label}"
        else:
            state, line = "not_checked", None
        rows += [_row(check, state, line) for check in _gpu_names()]
    # The worker's row is the live state, whatever the kept result said.
    rows = [
        _row("Worker", "passed" if worker.running else "failed") if r.check == "Worker" else r
        for r in rows
    ]
    rows.sort(key=lambda r: (_RANK[r.state], _ORDER.get(r.check, 99)))
    running = _running(row, job, now, worker.running)
    finished = None
    if not running:
        ends = [t for t in (row.api_finished_at, row.gpu_finished_at) if t is not None]
        finished = max(ends) if ends else None
    return View(
        id=row.id,
        started_at=row.created_at,
        finished_at=finished,
        running=running,
        rows=rows,
        passed=sum(1 for r in rows if r.state == "passed"),
        total=len(rows),
    )


async def latest(session: AsyncSession) -> HealthCheck | None:
    return await session.scalar(select(HealthCheck).order_by(HealthCheck.id.desc()).limit(1))


def _run_api_checks() -> list[dict[str, Any]]:
    return [asdict(result) for result in doctor.run_checks(engine=False)]


async def _api_half(sessions: async_sessionmaker[AsyncSession], check_id: int) -> None:
    try:
        results = await asyncio.to_thread(_run_api_checks)
    except Exception:  # noqa: BLE001 - a failed half is recorded as failed, never raised
        logger.exception("HEALTH | check %d: the API's checks failed", check_id)
        results = [{"name": name, "status": "FAIL", "detail": ""} for name in _api_names()]
    async with sessions() as session:
        row = await session.get(HealthCheck, check_id)
        if row is not None:
            row.api_results = results
            row.api_finished_at = datetime.now(UTC)
            await session.commit()


_tasks: set[asyncio.Task[None]] = set()


async def start(
    sessions: async_sessionmaker[AsyncSession], session: AsyncSession
) -> tuple[HealthCheck, bool]:
    """Start a check, or return the one running; returns it and whether it is new."""
    now = datetime.now(UTC)
    current = await latest(session)
    worker = await queries.worker_status(session)
    job = await _job(session, current.gpu_job_id) if current is not None else None
    if current is not None and _running(current, job, now, worker.running):
        return current, False
    row = HealthCheck()
    session.add(row)
    await session.flush()
    job, _ = await queue.add_job(session, HEALTH_CHECK, {"check_id": row.id})
    row.gpu_job_id = job.id
    kept = select(HealthCheck.id).order_by(HealthCheck.id.desc()).limit(KEEP)
    await session.execute(delete(HealthCheck).where(HealthCheck.id.not_in(kept)))
    await session.commit()
    await session.refresh(row)
    task = asyncio.create_task(_api_half(sessions, row.id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    logger.info("HEALTH | check %d started (job %d for the worker's checks)", row.id, job.id)
    return row, True
