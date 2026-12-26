"""Jump start's stored state, its choice of movies, and what the pages show of it, against a
real PostgreSQL server."""

from __future__ import annotations

import random
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import pipeline_settings
from marquee.db.models import (
    AppSetting,
    Artwork,
    Exemplar,
    Job,
    Movie,
    PosterRun,
    PreferenceEvent,
)
from marquee.jobs.handlers.poster_run import POSTER_RUN
from marquee.jobs.handlers.taste_rebuild import TASTE_REBUILD
from marquee.jobs.handlers.taste_seed import READ_ONLY, TASTE_SEED
from marquee.taste import jump_start

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
TARGET = 5


@pytest.fixture(autouse=True)
def small(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Five liked posters make a profile here, and there is none yet."""
    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", TARGET)
    profile = tmp_path / "profile.npz"
    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", profile)
    return profile


async def _movie(session: AsyncSession, n: int, **values: object) -> int:
    row = {"has_file": True, "tmdb_id": n, "tmdb_enriched_at": NOW, **values}
    movie = Movie(
        radarr_id=n,
        title=f"Movie {n}",
        sort_title=f"movie {n}",
        radarr_path=f"/radarr/Movie {n}",
        last_seen_at=NOW,
        **row,
    )
    session.add(movie)
    await session.flush()
    return movie.id


async def _movies(session: AsyncSession, count: int) -> list[int]:
    return [await _movie(session, n) for n in range(1, count + 1)]


async def _run(session: AsyncSession, movie_id: int, state: str, **values: object) -> int:
    run = PosterRun(
        movie_id=movie_id,
        state=state,
        run_folder=f"run-{movie_id}-{state}",
        started_at=NOW,
        finished_at=NOW,
        **values,
    )
    session.add(run)
    await session.flush()
    return run.id


async def _poster(session: AsyncSession, movie_id: int, origin: str) -> None:
    session.add(
        Artwork(
            movie_id=movie_id,
            artwork_kind="poster",
            file_name="poster.jpg",
            sha256="0" * 64,
            size_bytes=1,
            file_modified_at=NOW,
            origin=origin,
            first_seen_at=NOW,
            last_seen_at=NOW,
        )
    )
    await session.flush()


async def _liked(session: AsyncSession, movie_id: int, **values: object) -> None:
    digest = f"{movie_id:064x}"
    session.add(
        Exemplar(
            **{
                "movie_id": movie_id,
                "polarity": "positive",
                "weight": 1.0,
                "source": "seed",
                "state": "active",
                "sha256": digest,
                "file_name": f"{digest}.png",
                "staged_name": f"{movie_id}.png",
                "created_at": NOW,
                **values,
            }
        )
    )
    await session.flush()


async def _job(session: AsyncSession, kind: str, state: str, **values: object) -> Job:
    ended = state in ("succeeded", "failed", "cancelled")
    row = {"job_class": "gpu", "finished_at": NOW if ended else None, **values}
    job = Job(kind=kind, state=state, **row)
    session.add(job)
    await session.flush()
    return job


# ── The stored state ──────────────────────────────────────────────────────


@pytest.mark.db
async def test_the_state_is_one_row_and_none_means_off(db_session: AsyncSession) -> None:
    assert await jump_start.read(db_session) == jump_start.State()

    state = jump_start.State("active", True, jump_start.now(), (7, 9))
    await jump_start.write(db_session, state)
    await jump_start.write(db_session, state)
    await db_session.commit()

    assert await jump_start.read(db_session) == state
    row = await db_session.get(AppSetting, "jump_start")
    assert row is not None and row.value["batches"] == [7, 9]


@pytest.mark.parametrize("value", ["active", {"state": "paused"}, {}, [1]])
def test_a_row_that_cannot_be_read_counts_as_off(value: object) -> None:
    assert jump_start.parse(value) == jump_start.State()


def test_a_row_with_a_damaged_part_keeps_the_rest() -> None:
    row = {"state": "active", "hand_picked": "yes", "batches": [3, "4", True]}
    assert jump_start.parse(row) == jump_start.State("active", None, None, (3,))


def test_the_job_kinds_are_the_jobs_own_names() -> None:
    assert POSTER_RUN.name == jump_start.RUN_JOB
    assert TASTE_REBUILD.name == jump_start.REBUILD_JOB
    assert TASTE_SEED.name == jump_start.SEED_JOB


# ── How many ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("liked", "wanted"),
    [(0, 36), (12, 22), (25, 6), (28, 3), (29, 2), (30, 0), (31, 0)],
)
def test_a_fifth_more_than_is_missing_is_kept_in_play(liked: int, wanted: int) -> None:
    assert jump_start.wanted_in_play(liked, 30) == wanted


@pytest.mark.db
async def test_a_movie_is_in_play_once_awaiting_review_or_being_run(
    db_session: AsyncSession,
) -> None:
    waiting, both, running, failed, idle, gone = await _movies(db_session, 6)
    for movie in (waiting, both, gone):
        await _run(db_session, movie, "completed")
    await _run(db_session, failed, "failed")
    (await db_session.get_one(Movie, gone)).is_present = False
    await db_session.flush()

    assert await jump_start.in_play(db_session, {both, running}) == 3
    assert await jump_start.in_play(db_session, ()) == 2
    assert idle


# ── Which ─────────────────────────────────────────────────────────────────


async def _drawn(session: AsyncSession, **values: object) -> set[int]:
    options = {"hand_picked": None, "being_run": (), "rng": random.Random(1), **values}
    found = await jump_start.draw(session, 100, **options)  # type: ignore[arg-type]
    assert len(set(found)) == len(found)
    count = await jump_start.available(
        session,
        options["hand_picked"],  # type: ignore[arg-type]
        options["being_run"],  # type: ignore[arg-type]
    )
    assert count == len(found)
    return set(found)


@pytest.mark.db
async def test_only_movies_that_can_teach_something_new_are_drawn(
    db_session: AsyncSession,
) -> None:
    free = await _movie(db_session, 1)
    await _movie(db_session, 2, has_file=False)
    await _movie(db_session, 3, tmdb_id=None)
    await _movie(db_session, 4, tmdb_enriched_at=None)
    await _movie(db_session, 5, is_present=False)
    await _run(db_session, await _movie(db_session, 6), "completed")
    await _liked(db_session, await _movie(db_session, 7))
    being_run = await _movie(db_session, 8)
    # A liked poster taken back, a disliked one, and a blind run do not count.
    taken_back = await _movie(db_session, 9)
    await _liked(db_session, taken_back, state="removed", ended_at=NOW)
    disliked = await _movie(db_session, 10)
    await _liked(db_session, disliked, polarity="negative", staged_name=None)
    measured = await _movie(db_session, 11)
    await _run(db_session, measured, "completed", masked=True)

    found = await _drawn(db_session, being_run={being_run})
    assert found == {free, taken_back, disliked, measured}


@pytest.mark.db
async def test_the_librarys_posters_keep_their_movies_out_only_when_hand_picked(
    db_session: AsyncSession,
) -> None:
    picked, marquees, none = await _movies(db_session, 3)
    await _poster(db_session, picked, "library")
    await _poster(db_session, marquees, "marquee")

    assert await _drawn(db_session, hand_picked=True) == {marquees, none}
    assert await _drawn(db_session, hand_picked=False) == {picked, marquees, none}
    assert await _drawn(db_session, hand_picked=None) == {picked, marquees, none}


@pytest.mark.db
async def test_movies_whose_runs_all_failed_are_drawn_last(db_session: AsyncSession) -> None:
    failed, cancelled, never, failed_then_done = await _movies(db_session, 4)
    await _run(db_session, failed, "failed")
    await _run(db_session, cancelled, "cancelled")
    for state in ("failed", "completed"):
        await _run(db_session, failed_then_done, state)

    for number in range(20):
        found = await jump_start.draw(
            db_session, 3, hand_picked=None, being_run=(), rng=random.Random(number)
        )
        assert found[0] == never and set(found[1:]) == {failed, cancelled}


@pytest.mark.db
async def test_the_draw_is_random_and_fixed_by_its_source(db_session: AsyncSession) -> None:
    movies = await _movies(db_session, 10)

    async def draw(rng: random.Random) -> list[int]:
        return await jump_start.draw(db_session, 3, hand_picked=None, being_run=(), rng=rng)

    assert await draw(random.Random(4)) == await draw(random.Random(4))
    rng = random.Random(4)
    draws = [await draw(rng) for _ in range(300)]
    first = Counter(found[0] for found in draws)
    drawn = Counter(movie for found in draws for movie in found)
    # Every movie comes first sometimes, and none comes up much more than another.
    assert set(first) == set(movies)
    assert all(60 <= drawn[movie] <= 120 for movie in movies)


@pytest.mark.db
async def test_five_failures_in_a_row_hold_the_runs(db_session: AsyncSession) -> None:
    async def ended(state: str, minutes: int, kind: str = "poster_run") -> None:
        await _job(db_session, kind, state, finished_at=NOW + timedelta(minutes=minutes))

    for minute in range(4):
        await ended("failed", minute)
    assert not await jump_start.runs_held(db_session)
    # A cancelled run, a blind one, and one still queued say nothing.
    await ended("cancelled", 5)
    await ended("failed", 6, "poster_run_masked")
    await _job(db_session, "poster_run", "queued")
    assert not await jump_start.runs_held(db_session)

    await ended("failed", 7)
    assert await jump_start.runs_held(db_session)
    await ended("succeeded", 8)
    assert not await jump_start.runs_held(db_session)


# ── What the pages show ───────────────────────────────────────────────────


async def _status(session: AsyncSession, being_run: tuple[int, ...] = ()) -> jump_start.Status:
    return await jump_start.status(session, being_run)


async def _active(session: AsyncSession, hand_picked: bool | None = None) -> None:
    await jump_start.write(session, jump_start.State("active", hand_picked))


@pytest.mark.db
async def test_the_status_in_every_state_and_phase(db_session: AsyncSession, small: Path) -> None:
    movies = await _movies(db_session, 4)
    await _movie(db_session, 5, has_file=False)
    await _liked(db_session, movies[0])
    await _poster(db_session, movies[1], "library")

    assert await _status(db_session) == jump_start.Status(
        state="off",
        phase=None,
        target=TARGET,
        liked=1,
        movies=4,
        available=3,
        hand_picked=None,
        library_posters=1,
        reading=False,
        problem=None,
    )
    assert not (await _status(db_session)).locked

    await _active(db_session, True)
    found = await _status(db_session)
    assert (found.state, found.phase, found.locked) == ("active", "collecting", True)
    assert (found.hand_picked, found.available) == (True, 2)

    job = await _job(db_session, "taste_rebuild", "running")
    found = await _status(db_session)
    assert (found.phase, found.locked) == ("building", True)

    job.state = "succeeded"
    small.write_bytes(b"a profile")
    found = await _status(db_session)
    assert (found.phase, found.locked, found.problem) == ("ready", False, None)

    for name in ("stopped", "complete"):
        await jump_start.write(db_session, jump_start.State(name, True))
        found = await _status(db_session)
        assert (found.state, found.phase, found.locked) == (name, None, False)


@pytest.mark.db
@pytest.mark.parametrize(
    ("state", "values", "text"),
    [
        ("failed", {"error": "The GPU process stopped"}, "The GPU process stopped"),
        ("succeeded", {"result": {"skipped": "Up to date"}}, "Up to date"),
        ("cancelled", {}, "Canceled"),
        ("succeeded", {"result": {"skipped": None}}, None),
    ],
)
async def test_a_build_that_left_no_profile_is_the_problem(
    db_session: AsyncSession, state: str, values: dict, text: str | None
) -> None:
    for movie in await _movies(db_session, TARGET):
        await _liked(db_session, movie)
    await _active(db_session)
    assert (await _status(db_session)).problem is None
    await _job(db_session, "taste_rebuild", "failed", error="An older one")
    await _job(db_session, "taste_rebuild", state, **values)

    line = f"Taste profile: Not built: {text}"
    expected = jump_start.Problem("profile", line) if text else None
    assert (await _status(db_session)).problem == expected


@pytest.mark.db
async def test_a_read_that_made_nothing_still_read_the_library(db_session: AsyncSession) -> None:
    """Every movie it staged already had a liked poster, so no row says it was read."""
    assert not await jump_start.library_was_read(db_session)
    await _job(db_session, "taste_seed", "succeeded", payload={"build": False})
    assert await jump_start.library_was_read(db_session)
    # A full seed is another job, and a newer read that failed did not read it.
    await _job(db_session, "taste_seed", "failed", payload={}, error="No")
    assert await jump_start.library_was_read(db_session)
    await _job(db_session, "taste_seed", "failed", payload={"build": False}, error="No")
    assert not await jump_start.library_was_read(db_session)


@pytest.mark.db
async def test_a_library_that_was_not_read_is_the_problem_until_it_is(
    db_session: AsyncSession,
) -> None:
    (movie,) = await _movies(db_session, 1)
    await _active(db_session, True)
    read = await _job(db_session, "taste_seed", "running", payload=READ_ONLY)
    assert (await _status(db_session)).problem is None

    read.state, read.error = "failed", "No library poster could be read"
    await db_session.flush()
    assert (await _status(db_session)).problem == jump_start.Problem(
        "library", "Library posters: Not read: No library poster could be read"
    )
    # A cancelled read says so; one that built a profile is another job.
    await _job(db_session, "taste_seed", "cancelled", payload=READ_ONLY)
    await _job(db_session, "taste_seed", "failed", payload={}, error="A build")
    found = (await _status(db_session)).problem
    assert found is not None and found.text == "Library posters: Not read: Canceled"
    # The owner said a tool wrote them: nothing is missing.
    await _active(db_session, False)
    assert (await _status(db_session)).problem is None

    await _active(db_session, True)
    await _liked(db_session, movie)
    assert (await _status(db_session)).problem is None


@pytest.mark.db
async def test_the_library_is_being_read_while_the_newest_read_is_under_way(
    db_session: AsyncSession,
) -> None:
    await _active(db_session, True)
    assert not (await _status(db_session)).reading
    # A seed that also builds the profile is another job.
    await _job(db_session, "taste_seed", "running", payload={})
    assert not (await _status(db_session)).reading
    read = await _job(db_session, "taste_seed", "queued", payload=READ_ONLY)
    assert (await _status(db_session)).reading
    for state, reading in (("running", True), ("succeeded", False), ("failed", False)):
        read.state = state
        await db_session.flush()
        assert (await _status(db_session)).reading is reading


@pytest.mark.db
async def test_held_runs_are_the_problem_while_nothing_is_queued(
    db_session: AsyncSession,
) -> None:
    movies = await _movies(db_session, 2)
    await _active(db_session)
    for _ in range(5):
        await _job(db_session, "poster_run", "failed")

    assert (await _status(db_session)).problem == jump_start.Problem(
        "runs", "Runs: Not queued: Newest 5 runs failed"
    )
    # One is being tried, or nothing is left to queue.
    assert (await _status(db_session, (movies[0],))).problem is None
    for movie in movies:
        await _run(db_session, movie, "completed")
    assert (await _status(db_session)).problem is None


@pytest.mark.db
async def test_a_poster_chosen_in_an_unranked_run_counts_as_liked(
    db_session: AsyncSession,
) -> None:
    (movie,) = await _movies(db_session, 1)
    event = PreferenceEvent(
        movie_id=movie,
        action="select",
        exposed=[],
        context={},
        idempotency_key="one",
        created_at=NOW,
    )
    db_session.add(event)
    await db_session.flush()
    await _liked(db_session, movie, source="feedback", event_id=event.id, source_file="a.jpg")
    assert (await _status(db_session)).liked == 1
