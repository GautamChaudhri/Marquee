"""The System tab's health check: two halves, one at a time, the worker's states, and no
detail, path, or address in an answer."""

from __future__ import annotations

import subprocess
import sys
import threading
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.api import health_check
from marquee.db.engine import create_session_factory
from marquee.db.models import HealthCheck, Job
from marquee.jobs import queries
from marquee.jobs.handlers import health as health_job
from marquee.jobs.registry import JobContext

pytestmark = pytest.mark.db

SECRET_PATH = "/srv/secret-library/4K"
API_ROWS = [
    {"name": name, "status": "PASS", "detail": f"{SECRET_PATH} fine"}
    for name in health_check._api_names()
]
API_ROWS[0] = {"name": "Python", "status": "PASS", "detail": "3.12"}
API_ROWS[-1] = {"name": "Path mapping", "status": "FAIL", "detail": f"{SECRET_PATH} not mapped"}


@pytest.fixture(autouse=True)
def _signed_in(client: AsyncClient, api_key: str) -> None:
    client.headers["X-Api-Key"] = api_key


@pytest.fixture(autouse=True)
def _job_database(database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The job's handler builds its own engine; point it at the test database."""
    from marquee.db import engine as engine_module

    real = engine_module.create_engine
    monkeypatch.setattr(health_job, "create_engine", lambda url=None: real(database_url))


@pytest.fixture
def worker(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """Whether a worker holds the queue's lock, as the checks read it."""
    state = {"running": False}
    real = queries.worker_status

    async def status(session: Any) -> Any:
        found = await real(session)
        return queries.WorkerStatus(
            running=state["running"],
            since=None,
            queued=found.queued,
            running_jobs=found.running_jobs,
            failed=found.failed,
        )

    monkeypatch.setattr(queries, "worker_status", status)
    return state


@pytest.fixture(autouse=True)
def api_half(monkeypatch: pytest.MonkeyPatch) -> threading.Event:
    """The API's half answers fixed rows, once ``release`` is set."""
    release = threading.Event()
    release.set()

    def rows() -> list[dict[str, Any]]:
        release.wait(10)
        return [dict(row) for row in API_ROWS]

    monkeypatch.setattr(health_check, "_run_api_checks", rows)
    return release


async def _settle() -> None:
    for task in list(health_check._tasks):
        await task


async def test_nothing_before_the_first_check(client: AsyncClient) -> None:
    response = await client.get("/api/health/check")
    assert response.status_code == 200 and response.json() == {"check": None}


async def test_a_check_runs_its_api_half_here_and_its_gpu_half_as_a_job(
    client: AsyncClient, db_engine: AsyncEngine, worker: dict[str, bool]
) -> None:
    worker["running"] = True
    started = await client.post("/api/health/check")
    assert started.status_code == 202
    await _settle()
    body = (await client.get("/api/health/check")).json()["check"]
    assert body["total"] == 22 and body["running"] is True
    gpu = [row for row in body["rows"] if row["check"] in health_check.GPU_NAMES]
    async with create_session_factory(db_engine)() as session:
        job = await session.scalar(select(Job).where(Job.kind == "health_check"))
    assert {row["line"] for row in gpu} == {f"Job {job.id}"}
    # Problems first, with a line written for the page; the doctor's detail never shows.
    first = body["rows"][0]
    assert (first["check"], first["name"], first["state"]) == (
        "Path mapping",
        "Path mapping",
        "failed",
    )
    assert first["line"] == "Radarr folders do not map to local paths"
    assert SECRET_PATH not in started.text + str(body)

    # The worker's job writes its half.
    async def child(function: str, payload: dict) -> dict:
        assert function == health_job.CHILD_FUNCTION
        return {
            "results": [
                {"name": "ONNX Runtime", "status": "PASS", "detail": "CUDA"},
                {"name": "GPU", "status": "PASS", "detail": "a card"},
                {"name": "OCR", "status": "PASS", "detail": "gpu:0"},
                {"name": "CUDA kernel cache", "status": "WARN", "detail": f"{SECRET_PATH}: full"},
            ]
        }

    ctx = JobContext(job.id, job.payload, threading.Event(), lambda *_: None, gpu_runner=child)
    await health_job.health_check(ctx)
    async with create_session_factory(db_engine)() as session:
        await session.execute(
            Job.__table__.update().where(Job.id == job.id).values(state="succeeded")
        )
        await session.commit()
    done = (await client.get("/api/health/check")).json()["check"]
    assert done["running"] is False and done["finished_at"] is not None
    assert done["passed"] == 19 and done["total"] == 22
    cache = next(r for r in done["rows"] if r["check"] == "CUDA kernel cache")
    assert cache["state"] == "warning" and SECRET_PATH not in cache["line"]
    # The worker judged the library folders: none are set here, and the page says so.
    folders = next(r for r in done["rows"] if r["check"] == "Library folders")
    assert (folders["state"], folders["line"]) == ("failed", health_check.NOT_SET_LINE)


async def test_one_check_at_a_time(
    client: AsyncClient, api_half: threading.Event, worker: dict[str, bool]
) -> None:
    api_half.clear()
    first = await client.post("/api/health/check")
    again = await client.post("/api/health/check")
    assert (first.status_code, again.status_code) == (202, 200)
    assert first.json()["id"] == again.json()["id"]
    waiting = [
        r
        for r in again.json()["rows"]
        if r["check"] not in health_check.GPU_NAMES and r["check"] != "Worker"
    ]
    assert {r["state"] for r in waiting} == {"waiting"}
    api_half.set()
    await _settle()


async def test_without_a_worker_the_gpu_rows_are_not_checked_and_the_worker_is_live(
    client: AsyncClient, db_engine: AsyncEngine, worker: dict[str, bool]
) -> None:
    worker["running"] = False
    await client.post("/api/health/check")
    await _settle()
    body = (await client.get("/api/health/check")).json()["check"]
    gpu = [r for r in body["rows"] if r["check"] in health_check.GPU_NAMES]
    assert {(r["state"], r["line"]) for r in gpu} == {("not_checked", "Worker stopped")}
    # With no worker the check is finished once its API half ends, and can run again.
    assert body["running"] is False and body["finished_at"] is not None
    row = next(r for r in body["rows"] if r["check"] == "Worker")
    assert row["state"] == "failed"
    assert body["passed"] < body["total"]  # never counted as passed
    # The worker runs again: the kept result no longer says it is stopped.
    worker["running"] = True
    later = (await client.get("/api/health/check")).json()["check"]
    assert next(r for r in later["rows"] if r["check"] == "Worker")["state"] == "passed"


async def test_only_the_newest_checks_are_kept(
    client: AsyncClient, db_engine: AsyncEngine, worker: dict[str, bool]
) -> None:
    for _ in range(health_check.KEEP + 2):
        await client.post("/api/health/check")
        await _settle()
        async with create_session_factory(db_engine)() as session:
            await session.execute(Job.__table__.update().values(state="cancelled"))
            await session.commit()
    async with create_session_factory(db_engine)() as session:
        assert len(list(await session.scalars(select(HealthCheck)))) == health_check.KEEP


def test_the_api_half_loads_no_model() -> None:
    """The API's checks run in a process that never imports ONNX Runtime or PaddlePaddle."""
    code = (
        "import sys\n"
        "from marquee import doctor\n"
        "doctor.CHECKS = tuple(c for c in doctor.CHECKS if c.__name__ in "
        "('check_python', 'check_core_models', 'check_style_models', 'check_model_manifest',"
        " 'check_onnx_runtime', 'check_gpu', 'check_ocr', 'check_cuda_kernel_cache'))\n"
        "names = [r.name for r in doctor.run_checks('all', engine=False)]\n"
        "print(names)\n"
        "print(any(m in sys.modules for m in ('onnxruntime', 'paddle', 'paddleocr')))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=True
    ).stdout.splitlines()
    assert out[-1] == "False"
    assert "GPU" not in out[-2] and "Python" in out[-2]


def test_every_check_has_a_plain_name_and_a_line() -> None:
    assert set(health_check.PAGE) == set(health_check._ORDER)
    for name, line in health_check.PAGE.values():
        # One phrase has no full stop; two sentences each end with one.
        assert name and line.endswith(".") == (". " in line)
        assert "/" not in line


async def test_the_job_refuses_a_bad_payload() -> None:
    ctx = JobContext(1, {}, threading.Event(), lambda *_: None, gpu_runner=None)
    with pytest.raises(Exception, match="check_id"):
        await health_job.health_check(ctx)


async def test_a_check_run_again_without_a_worker_gets_the_queued_jobs_results(
    client: AsyncClient, db_engine: AsyncEngine, worker: dict[str, bool]
) -> None:
    """Two presses with no worker share one queued job (its dedupe key); when a worker runs
    it, the newest check shows the GPU results, not only the first one the payload names."""
    worker["running"] = False
    first = await client.post("/api/health/check")
    await _settle()
    second = await client.post("/api/health/check")
    await _settle()
    assert (first.status_code, second.status_code) == (202, 202)
    assert first.json()["id"] != second.json()["id"]
    async with create_session_factory(db_engine)() as session:
        jobs = list(await session.scalars(select(Job).where(Job.kind == "health_check")))
    assert len(jobs) == 1 and jobs[0].payload["check_id"] == first.json()["id"]

    worker["running"] = True

    async def child(function: str, payload: dict) -> dict:
        return {
            "results": [
                {"name": name, "status": "PASS", "detail": ""} for name in health_check.CHILD_NAMES
            ]
        }

    job = jobs[0]
    ctx = JobContext(job.id, job.payload, threading.Event(), lambda *_: None, gpu_runner=child)
    await health_job.health_check(ctx)
    async with create_session_factory(db_engine)() as session:
        await session.execute(
            Job.__table__.update().where(Job.id == job.id).values(state="succeeded")
        )
        await session.commit()
    latest = (await client.get("/api/health/check")).json()["check"]
    assert latest["id"] == second.json()["id"]
    gpu = [r for r in latest["rows"] if r["check"] in health_check.CHILD_NAMES]
    assert {r["state"] for r in gpu} == {"passed"}
    assert latest["running"] is False


def test_no_line_of_the_page_tells_the_owner_to_run_a_command() -> None:
    lines = [problem for _, problem in health_check.PAGE.values()]
    assert not [line for line in lines if "marquee " in line or "docker" in line]
