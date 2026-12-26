"""The jump start routes, and Run type held at Unranked on the settings route."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.config import pipeline_settings, settings
from marquee.db.engine import create_session_factory
from marquee.db.models import Artwork, Exemplar, Job, Movie
from marquee.fs.paths import PathMapper, RootMapping
from marquee.jobs.handlers import taste_seed

pytestmark = pytest.mark.db
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
ROUTES = [
    ("GET", "/api/jump-start", None),
    ("POST", "/api/jump-start/start", {}),
    ("POST", "/api/jump-start/stop", None),
    ("POST", "/api/jump-start/finish", {"run_type": "ranked"}),
]
LOCKED = {
    "detail": "Run type: Locked to Unranked until jump start is complete",
    "code": "jump_start_active",
}


@pytest.fixture
def headers(api_key: str) -> dict[str, str]:
    return {"X-Api-Key": api_key}


@pytest.fixture(autouse=True)
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The path of the profile this installation does not have yet."""
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_DIR", tmp_path / "data" / "ml" / "seed")
    path = tmp_path / "data" / "ml" / "profile.npz"
    path.parent.mkdir(parents=True)
    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", path)

    async def mapper(_session: AsyncSession) -> PathMapper:
        return PathMapper([RootMapping(PurePosixPath("/radarr"), tmp_path)])

    monkeypatch.setattr(taste_seed.library_folders, "mapper", mapper)
    return path


def _library_poster(movie_id: int) -> Artwork:
    return Artwork(
        movie_id=movie_id,
        artwork_kind="poster",
        file_name="poster.jpg",
        sha256="0" * 64,
        size_bytes=1,
        file_modified_at=NOW,
        origin="library",
        first_seen_at=NOW,
        last_seen_at=NOW,
    )


async def _library(db_engine: AsyncEngine, count: int, *, posters: int = 0) -> None:
    async with create_session_factory(db_engine)() as session:
        for n in range(1, count + 1):
            movie = Movie(
                radarr_id=n,
                title=f"Movie {n}",
                sort_title=f"movie {n:03d}",
                radarr_path=f"/radarr/Movie {n}",
                has_file=True,
                tmdb_id=n,
                tmdb_enriched_at=NOW,
                last_seen_at=NOW,
            )
            session.add(movie)
            await session.flush()
            if n <= posters:
                session.add(_library_poster(movie.id))
        await session.commit()


async def _ended(db_engine: AsyncEngine, kind: str, state: str, error: str | None = None) -> None:
    """A job of this kind, in this state."""
    async with create_session_factory(db_engine)() as session:
        finished = None if state == "queued" else NOW
        session.add(Job(kind=kind, job_class="gpu", state=state, error=error, finished_at=finished))
        await session.commit()


async def _queued(db_engine: AsyncEngine, kind: str) -> int:
    async with create_session_factory(db_engine)() as session:
        jobs = await session.scalars(select(Job).where(Job.kind == kind, Job.state == "queued"))
        return len(jobs.all())


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
async def test_every_route_needs_the_key(
    client: AsyncClient, method: str, path: str, body: dict | None
) -> None:
    assert (await client.request(method, path, json=body)).status_code == 401


async def test_from_start_to_finish(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine, profile: Path
) -> None:
    await _library(db_engine, 50, posters=3)
    before = await client.get("/api/jump-start", headers=headers)
    assert before.status_code == 200
    assert before.json() == {
        "state": "off",
        "phase": None,
        "target": 30,
        "liked": 0,
        "movies": 50,
        "available": 50,
        "hand_picked": None,
        "library_posters": 3,
        "reading": False,
        "locked": False,
        "problem": None,
    }

    asked = await client.post("/api/jump-start/start", json={}, headers=headers)
    assert (asked.status_code, asked.json()["detail"]) == (422, "Hand-picked: Required")

    started = await client.post(
        "/api/jump-start/start", json={"hand_picked": False}, headers=headers
    )
    assert started.status_code == 200
    assert started.json() == {
        **before.json(),
        "state": "active",
        "phase": "collecting",
        "available": 14,
        "hand_picked": False,
        "locked": True,
    }
    assert await _queued(db_engine, "poster_run") == 36
    assert (await client.get("/api/jump-start", headers=headers)).json() == started.json()

    early = await client.post(
        "/api/jump-start/finish", json={"run_type": "ranked"}, headers=headers
    )
    assert (early.status_code, early.json()["detail"]) == (
        409,
        "Not saved: The taste profile is not built",
    )
    profile.write_bytes(b"a profile")
    ready = (await client.get("/api/jump-start", headers=headers)).json()
    assert (ready["phase"], ready["locked"]) == ("ready", False)
    finished = await client.post(
        "/api/jump-start/finish", json={"run_type": "ranked"}, headers=headers
    )
    assert (finished.status_code, finished.json()["state"]) == (200, "complete")
    values = (await client.get("/api/settings", headers=headers)).json()["values"]
    assert values["run_type"] == "ranked"

    again = await client.post("/api/jump-start/start", json={}, headers=headers)
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Not started: A taste profile exists",
    )


async def test_stop_answers_where_it_stands_and_refuses_twice(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    refused = await client.post("/api/jump-start/start", json={}, headers=headers)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Not started: Library not synced yet",
    )
    await _library(db_engine, 4)
    await client.post("/api/jump-start/start", json={}, headers=headers)
    assert await _queued(db_engine, "poster_run") == 4

    stopped = await client.post("/api/jump-start/stop", headers=headers)
    assert stopped.status_code == 200
    assert (stopped.json()["state"], stopped.json()["locked"]) == ("stopped", False)
    assert await _queued(db_engine, "poster_run") == 0
    again = await client.post("/api/jump-start/stop", headers=headers)
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Not stopped: Jump start is not active",
    )


async def test_a_first_start_refuses_a_library_that_is_enough_or_cannot_be_read(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    async def start() -> tuple[int, str]:
        response = await client.post(
            "/api/jump-start/start", json={"hand_picked": True}, headers=headers
        )
        return response.status_code, response.json()["detail"]

    await _library(db_engine, 40)
    assert await start() == (
        409,
        "Not started: No posters named poster found in the movie folders. Set the poster file "
        "name in Settings, Automation, then sync the library.",
    )
    async with create_session_factory(db_engine)() as session:
        for movie_id in (await session.scalars(select(Movie.id).order_by(Movie.id))).all()[:31]:
            session.add(_library_poster(movie_id))
        await session.commit()
    assert await start() == (
        409,
        "Not started: 31 hand-picked library posters are enough. "
        "Build the taste profile from them.",
    )
    assert (await client.get("/api/jump-start", headers=headers)).json()["state"] == "off"


async def test_finish_is_refused_while_it_is_not_active(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine, profile: Path
) -> None:
    await _library(db_engine, 4)
    profile.write_bytes(b"a profile")
    response = await client.post(
        "/api/jump-start/finish", json={"run_type": "ranked"}, headers=headers
    )
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "Not saved: Jump start is not active",
    )


async def test_stop_while_the_profile_is_built_and_once_it_is(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine, profile: Path
) -> None:
    await _library(db_engine, 4)
    await client.post("/api/jump-start/start", json={}, headers=headers)
    await _ended(db_engine, "taste_rebuild", "queued")
    building = (await client.get("/api/jump-start", headers=headers)).json()
    assert (building["phase"], building["locked"]) == ("building", True)
    stopped = await client.post("/api/jump-start/stop", headers=headers)
    assert (stopped.status_code, stopped.json()["state"]) == (200, "stopped")
    # The build goes on: only what jump start queued is canceled.
    assert await _queued(db_engine, "taste_rebuild") == 1

    await client.post("/api/jump-start/start", json={}, headers=headers)
    profile.write_bytes(b"a profile")
    ready = await client.post("/api/jump-start/stop", headers=headers)
    assert (ready.status_code, ready.json()["detail"]) == (
        409,
        "Not stopped: A taste profile exists",
    )


async def test_runs_that_fail_and_a_build_that_fails_are_problems(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    async def problem() -> dict | None:
        return (await client.get("/api/jump-start", headers=headers)).json()["problem"]

    await _library(db_engine, 50)
    await client.post("/api/jump-start/start", json={}, headers=headers)
    assert await problem() is None
    async with create_session_factory(db_engine)() as session:
        await session.execute(
            update(Job).where(Job.kind == "poster_run").values(state="failed", finished_at=NOW)
        )
        await session.commit()
    assert await problem() == {
        "kind": "runs",
        "text": "Runs: Not queued: Newest 5 runs failed",
    }

    async with create_session_factory(db_engine)() as session:
        for movie_id in (await session.scalars(select(Movie.id).order_by(Movie.id))).all()[:30]:
            session.add(
                Exemplar(
                    movie_id=movie_id,
                    polarity="positive",
                    weight=1.0,
                    source="seed",
                    state="active",
                    sha256=f"{movie_id:064x}",
                    file_name=f"{movie_id:064x}.png",
                    staged_name=f"{movie_id}.png",
                    created_at=NOW,
                )
            )
        await session.commit()
    await _ended(db_engine, "taste_rebuild", "cancelled")
    assert await problem() == {
        "kind": "profile",
        "text": "Taste profile: Not built: Canceled",
    }
    await _ended(db_engine, "taste_rebuild", "failed", error="The GPU process stopped")
    assert await problem() == {
        "kind": "profile",
        "text": "Taste profile: Not built: The GPU process stopped",
    }


async def test_a_problem_is_answered_with_its_kind(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    await _library(db_engine, 10, posters=2)
    started = await client.post(
        "/api/jump-start/start", json={"hand_picked": True}, headers=headers
    )
    assert started.status_code == 200
    assert (started.json()["reading"], started.json()["problem"]) == (True, None)
    assert await _queued(db_engine, "taste_seed") == 1
    async with create_session_factory(db_engine)() as session:
        job = await session.scalar(select(Job).where(Job.kind == "taste_seed"))
        assert job is not None
        job.state, job.error, job.finished_at = "failed", "No library poster could be read", NOW
        await session.commit()
    failed = (await client.get("/api/jump-start", headers=headers)).json()
    assert failed["reading"] is False
    assert failed["problem"] == {
        "kind": "library",
        "text": "Library posters: Not read: No library poster could be read",
    }


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("start", {"hand_picked": "yes"}),
        ("start", {"posters": True}),
        ("finish", {}),
        ("finish", {"run_type": "both"}),
    ],
)
async def test_a_body_that_says_something_else_is_refused(
    client: AsyncClient, headers: dict[str, str], path: str, body: dict
) -> None:
    response = await client.post(f"/api/jump-start/{path}", json=body, headers=headers)
    assert response.status_code == 422


async def test_run_type_is_held_while_every_other_setting_saves(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine, profile: Path
) -> None:
    async def save(**values: object) -> tuple[int, dict]:
        response = await client.put("/api/settings", json=values, headers=headers)
        return response.status_code, response.json()

    await _library(db_engine, 4)
    await client.post("/api/jump-start/start", json={}, headers=headers)

    assert await save(run_type="ranked") == (409, LOCKED)
    # All or nothing: what was sent with it is not saved either.
    assert await save(run_type="ranked", retention_days=12) == (409, LOCKED)
    status, body = await save(retention_days=31, run_type="unranked")
    assert (status, body["values"]["retention_days"], body["values"]["run_type"]) == (
        200,
        31,
        "unranked",
    )
    assert (await save(run_new_movies=True, deploy_policy="missing"))[0] == 200
    assert (await client.get("/api/jump-start", headers=headers)).json()["state"] == "active"

    # Built: saving Run type is the owner's choice, and ends it. A save that is refused does not.
    profile.write_bytes(b"a profile")
    assert (await save(run_type="ranked", retention_days=0))[0] == 422
    assert (await client.get("/api/jump-start", headers=headers)).json()["state"] == "active"
    status, body = await save(run_type="ranked")
    assert (status, body["values"]["run_type"]) == (200, "ranked")
    assert (await client.get("/api/jump-start", headers=headers)).json()["state"] == "complete"
