"""Jump start's jobs against a real PostgreSQL server: starting it, what tops its queue up,
stopping it, and ending it."""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee.config import pipeline_settings, settings
from marquee.db.engine import create_session_factory
from marquee.db.models import (
    Artwork,
    Deployment,
    Exemplar,
    Job,
    Movie,
    PosterRun,
    PreferenceEvent,
    RunCandidate,
    TasteProfile,
)
from marquee.fs.paths import FoldersNotSetError, PathMapper, RootMapping
from marquee.jobs import jump_start, queue, review
from marquee.jobs.handlers import KINDS, taste_seed
from marquee.jobs.handlers.poster_run import enqueue_run, enqueue_runs
from marquee.jobs.handlers.taste_rebuild import add_rebuild
from marquee.jobs.registry import CLASS_LIMITS
from marquee.library import app_settings
from marquee.taste import jump_start as state_of
from marquee.taste import seed

pytestmark = pytest.mark.db
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
TARGET = 5
IN_PLAY = 6
"""What is kept in play with none liked: a fifth more than the target."""

Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> Sessions:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
def installation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An installation with no profile that needs five liked posters; the profile's path."""
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", TARGET)
    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_DIR", tmp_path / "data" / "ml" / "seed")
    profile = tmp_path / "data" / "ml" / "profile.npz"
    profile.parent.mkdir(parents=True)
    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", profile)

    async def mapper(_session: AsyncSession) -> PathMapper:
        return PathMapper([RootMapping(PurePosixPath("/radarr"), tmp_path)])

    monkeypatch.setattr(taste_seed.library_folders, "mapper", mapper)
    return profile


async def _library(sessions: Sessions, count: int, *, posters: int = 0) -> list[int]:
    """``count`` movies that can be run, the first ``posters`` of them with a library poster."""
    async with sessions() as session:
        ids = []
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
            ids.append(movie.id)
            if n <= posters:
                session.add(
                    Artwork(
                        movie_id=movie.id,
                        artwork_kind="poster",
                        file_name="poster.jpg",
                        sha256="0" * 64,
                        size_bytes=1,
                        file_modified_at=NOW,
                        origin="library",
                        first_seen_at=NOW,
                        last_seen_at=NOW,
                    )
                )
        await session.commit()
        return ids


async def _start(sessions: Sessions, answer: bool | None = None) -> state_of.Status:
    async with sessions() as session:
        return await jump_start.start(session, answer)


async def _state(sessions: Sessions) -> state_of.State:
    async with sessions() as session:
        return await state_of.read(session)


async def _jobs(sessions: Sessions, kind: str, *states: str) -> list[Job]:
    async with sessions() as session:
        rows = await session.scalars(select(Job).where(Job.kind == kind).order_by(Job.id))
        return [job for job in rows if not states or job.state in states]


async def _queued(sessions: Sessions) -> list[int]:
    """The movies with a run queued, in the order the worker takes them."""
    return [job.payload["movie_id"] for job in await _jobs(sessions, "poster_run", "queued")]


async def _claim(sessions: Sessions) -> Job:
    async with sessions() as session:
        job = await queue.claim(session, list(CLASS_LIMITS))
    assert job is not None
    return job


async def _run_next(sessions: Sessions, outcome: str) -> int:
    """The worker's part in the next queued run: claim it, leave its record, and end it."""
    job = await _claim(sessions)
    assert job.kind == "poster_run"
    async with sessions() as session:
        await _record_run(session, job, "completed" if outcome == "succeed" else outcome)
        if outcome == "succeed":
            await queue.succeed(session, job.id, {})
        elif outcome == "failed":
            await queue.fail(session, job.id, "TMDB token missing", permanent=True)
        else:
            await queue.mark_cancelled(session, job.id, "Canceled")
    return job.payload["movie_id"]


async def _record_run(session: AsyncSession, job: Job, state: str) -> None:
    run = PosterRun(
        movie_id=job.payload["movie_id"],
        job_id=job.id,
        state=state,
        run_type="unranked",
        run_folder=f"{job.id:08d}-movie",
        started_at=NOW,
        finished_at=NOW + timedelta(minutes=job.id),
    )
    session.add(run)
    await session.flush()
    folder = settings.runs_dir / run.run_folder
    folder.mkdir(parents=True)
    data = f"poster of {job.payload['movie_id']}".encode()
    (folder / "a.jpg").write_bytes(data)
    (folder / "run.json").write_text(json.dumps({}))
    session.add(
        RunCandidate(
            run_id=run.id,
            source_file="a.jpg",
            sha256=hashlib.sha256(data).hexdigest(),
            stack_rank=1,
        )
    )
    await session.commit()


async def _answer(sessions: Sessions, movie_id: int, action: str) -> int:
    """Answer the movie's newest run; the event's id."""
    async with sessions() as session:
        run = await session.scalar(
            select(PosterRun).where(PosterRun.movie_id == movie_id).order_by(PosterRun.id.desc())
        )
        assert run is not None
        candidate = await session.scalar(
            select(RunCandidate.id).where(RunCandidate.run_id == run.id)
        )
        result = await review.submit(
            session,
            run_id=run.id,
            action=action,
            candidate_id=candidate if action == "select" else None,
            idempotency_key=f"{action}-{run.id}",
            deploy=False,
        )
        return result.outcome.event.id


async def _fail_runs(sessions: Sessions, count: int) -> None:
    """``count`` runs that failed before today, of no movie of this library."""
    async with sessions() as session:
        for n in range(count):
            session.add(
                Job(
                    kind="poster_run",
                    job_class="gpu",
                    state="failed",
                    payload={"movie_id": 9000 + n},
                    finished_at=NOW - timedelta(days=1),
                )
            )
        await session.commit()


# ── Starting ──────────────────────────────────────────────────────────────


async def test_start_queues_runs_of_random_movies_and_sets_the_run_type(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    movies = await _library(sessions, 20)
    monkeypatch.setattr(jump_start, "RANDOM", random.Random(7))

    found = await _start(sessions)

    assert (found.state, found.phase, found.locked) == ("active", "collecting", True)
    assert (found.liked, found.target, found.available) == (0, TARGET, 20 - IN_PLAY)
    queued = await _queued(sessions)
    assert queued == random.Random(7).sample(movies, IN_PLAY)
    async with sessions() as session:
        assert await app_settings.read(session, "run_type") == "unranked"
    state = await _state(sessions)
    (parent,) = await _jobs(sessions, "batch")
    assert state.batches == (parent.id,) and state.started_at is not None
    assert parent.payload == {"scope": "jump-start", "movies": IN_PLAY}

    # Again: nothing is short, so nothing is queued, and the start is the first one's.
    assert (await _start(sessions)) == found
    assert await _queued(sessions) == queued
    assert await _state(sessions) == state


async def test_start_refuses_without_a_library_and_with_a_profile(
    sessions: Sessions, installation: Path
) -> None:
    with pytest.raises(
        jump_start.JumpStartRefusedError, match="^Not started: Library not synced yet$"
    ):
        await _start(sessions)
    await _library(sessions, 3)
    installation.write_bytes(b"a profile")
    with pytest.raises(
        jump_start.JumpStartRefusedError, match="^Not started: A taste profile exists$"
    ):
        await _start(sessions)
    # One that was registered and lost comes back by a rebuild, from fewer posters.
    installation.unlink()
    async with sessions() as session:
        session.add(
            TasteProfile(
                sha256="a" * 64,
                revision="b" * 64,
                source="seed",
                positives=30,
                negatives=0,
                positive_movie_ids=[],
                file_name=f"{'a' * 64}.npz",
                is_active=True,
            )
        )
        await session.commit()
    with pytest.raises(jump_start.JumpStartRefusedError, match="A taste profile exists"):
        await _start(sessions)
    assert await _state(sessions) == state_of.State()
    assert await _jobs(sessions, "poster_run") == []


async def test_start_asks_about_the_librarys_posters_once(sessions: Sessions) -> None:
    await _library(sessions, 10, posters=2)
    with pytest.raises(jump_start.AnswerRequiredError, match="^Hand-picked: Required$"):
        await _start(sessions)
    assert await _state(sessions) == state_of.State()

    found = await _start(sessions, False)
    assert (found.state, found.hand_picked, found.library_posters) == ("active", False, 2)
    assert await _jobs(sessions, "taste_seed") == []
    assert len(await _queued(sessions)) == IN_PLAY
    # Without an answer, the one given before stands.
    assert (await _start(sessions)).hand_picked is False


async def test_a_hand_picked_library_is_read_before_any_run_is_queued(
    sessions: Sessions,
) -> None:
    movies = await _library(sessions, 12, posters=2)

    found = await _start(sessions, True)

    assert (found.state, found.hand_picked, found.problem) == ("active", True, None)
    (read,) = await _jobs(sessions, "taste_seed")
    assert read.payload == taste_seed.READ_ONLY
    assert await _queued(sessions) == []
    # Nor by anything else that tops the queue up while it is read, or by a second start.
    async with sessions() as session:
        assert await jump_start.top_up(session) is None
    await _start(sessions, True)
    assert len(await _jobs(sessions, "taste_seed")) == 1 and await _queued(sessions) == []

    # Its end queues what is then missing: three more, and a fifth on top.
    async with sessions() as session:
        await _like(session, movies[:2])
        assert (await _claim(sessions)).id == read.id
        await queue.succeed(session, read.id, {})
    queued = await _queued(sessions)
    assert len(queued) == 4 and not set(queued) & set(movies[:2])
    # Read once, it is not read again.
    await _start(sessions, True)
    assert len(await _jobs(sessions, "taste_seed")) == 1


async def _like(session: AsyncSession, movie_ids: list[int]) -> None:
    """The library posters of these movies, as the read makes them training posters."""
    for movie_id in movie_ids:
        digest = f"{movie_id:064x}"
        session.add(
            Exemplar(
                movie_id=movie_id,
                polarity="positive",
                weight=1.0,
                source="seed",
                state="active",
                sha256=digest,
                file_name=f"{digest}.png",
                staged_name=f"{movie_id}.png",
                created_at=NOW,
            )
        )
    await session.commit()


@pytest.mark.parametrize("ending", ["failed", "cancelled", "cancelled while queued"])
async def test_a_read_that_fails_or_is_cancelled_still_opens_the_queue(
    sessions: Sessions, ending: str
) -> None:
    movies = await _library(sessions, 12, posters=2)
    await _start(sessions, True)
    (read,) = await _jobs(sessions, "taste_seed")
    async with sessions() as session:
        if ending == "cancelled while queued":
            await queue.request_cancel(session, read.id)
        else:
            assert (await _claim(sessions)).id == read.id
            if ending == "failed":
                await queue.fail(session, read.id, "The share did not answer", permanent=True)
            else:
                await queue.mark_cancelled(session, read.id, "Canceled")

    queued = await _queued(sessions)
    assert len(queued) == IN_PLAY and not set(queued) & set(movies[:2])
    async with sessions() as session:
        problem = (await jump_start.status(session)).problem
    reason = "The share did not answer" if ending == "failed" else "Canceled"
    assert problem == state_of.Problem("library", f"Library posters: Not read: {reason}")

    # "Try again" is a start: the library is read again, and the queue stays as it is.
    found = await _start(sessions, True)
    assert found.problem is None
    assert [job.state for job in await _jobs(sessions, "taste_seed")][1:] == ["queued"]
    assert await _queued(sessions) == queued


async def test_a_library_of_hand_picks_that_is_enough_is_built_from_instead(
    sessions: Sessions,
) -> None:
    await _library(sessions, 10, posters=TARGET)
    with pytest.raises(
        jump_start.JumpStartRefusedError,
        match=r"^Not started: 5 hand-picked library posters are enough\. "
        r"Build the taste profile from them\.$",
    ):
        await _start(sessions, True)
    assert await _state(sessions) == state_of.State()
    # Not hand-picked: they say nothing about the owner's taste.
    assert (await _start(sessions, False)).state == "active"


async def test_beside_posters_already_chosen_even_a_large_library_is_read(
    sessions: Sessions,
) -> None:
    """The seed's build is refused once a training poster exists, so the read takes the
    library in, and queues the build itself."""
    movies = await _library(sessions, 10, posters=TARGET)
    async with sessions() as session:
        event = PreferenceEvent(
            movie_id=movies[-1],
            action="select",
            exposed=[],
            context={},
            idempotency_key="chosen",
            created_at=NOW,
        )
        session.add(event)
        await session.flush()
        session.add(
            Exemplar(
                movie_id=movies[-1],
                polarity="positive",
                weight=1.0,
                source="feedback",
                source_file="a.jpg",
                event_id=event.id,
                state="active",
                sha256="c" * 64,
                file_name=f"{'c' * 64}.jpg",
                staged_name="chosen.png",
                created_at=NOW,
            )
        )
        await session.commit()
    found = await _start(sessions, True)
    assert (found.state, found.liked) == ("active", 1)
    assert len(await _jobs(sessions, "taste_seed", "queued")) == 1


async def _deployed(sessions: Sessions, movie_id: int) -> None:
    async with sessions() as session:
        session.add(
            Deployment(
                movie_id=movie_id,
                artwork_kind="poster",
                action="deploy",
                initiated_by="owner",
                file_name="poster.jpg",
                new_sha256="a" * 64,
                new_size_bytes=1,
            )
        )
        await session.commit()


async def _end_read(sessions: Sessions, state: str, error: str | None = None) -> None:
    """The worker's part in the queued read of the library, which makes nothing."""
    job = await _claim(sessions)
    assert (job.kind, job.payload) == ("taste_seed", taste_seed.READ_ONLY)
    async with sessions() as session:
        if state == "succeeded":
            await queue.succeed(session, job.id, {"exemplars": 0})
        else:
            assert state == "failed"
            await queue.fail(session, job.id, error or "No", permanent=True)


def _unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def not_set(_session: AsyncSession) -> PathMapper:
        raise FoldersNotSetError()

    monkeypatch.setattr(taste_seed.library_folders, "mapper", not_set)


async def test_a_library_marquee_wrote_to_is_still_asked_about_and_read(
    sessions: Sessions,
) -> None:
    """The seed refuses such a library whole; the read takes only what is the library's own.
    So it is never too large a library to read either: the seed could not build from it."""
    movies = await _library(sessions, 20, posters=TARGET)
    await _deployed(sessions, movies[-1])
    with pytest.raises(jump_start.AnswerRequiredError):
        await _start(sessions)
    assert (await _start(sessions, True)).state == "active"
    assert len(await _jobs(sessions, "taste_seed", "queued")) == 1


@pytest.mark.parametrize("stopped", [False, True])
async def test_a_read_that_failed_can_be_tried_again_after_a_choice_was_deployed(
    sessions: Sessions, stopped: bool
) -> None:
    await _library(sessions, 20, posters=2)
    await _start(sessions, True)
    await _end_read(sessions, "failed", "The share did not answer")
    chosen = await _run_next(sessions, "succeed")
    await _answer(sessions, chosen, "select")
    await _deployed(sessions, chosen)
    if stopped:
        async with sessions() as session:
            await jump_start.stop(session)

    found = await _start(sessions)

    assert (found.state, found.hand_picked, found.problem) == ("active", True, None)
    assert [job.state for job in await _jobs(sessions, "taste_seed")] == ["failed", "queued"]


async def test_only_the_first_start_is_refused_for_a_library_that_cannot_be_read(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _library(sessions, 20, posters=2)
    with monkeypatch.context() as patch:
        _unreadable(patch)
        with pytest.raises(jump_start.JumpStartRefusedError, match="^Not started: Library folders"):
            await _start(sessions, True)
    assert await _state(sessions) == state_of.State()

    await _start(sessions, True)
    await _end_read(sessions, "failed", "The share did not answer")
    async with sessions() as session:
        await queue.request_cancel(session, (await _state(sessions)).batches[0])
    _unreadable(monkeypatch)
    problem = state_of.Problem("library", "Library posters: Not read: The share did not answer")
    for _ in range(2):
        # Repeated, then going on after a stop: the runs are queued, the reason stays.
        found = await _start(sessions, True)
        assert (found.state, found.problem) == ("active", problem)
        assert len(await _queued(sessions)) == IN_PLAY
        async with sessions() as session:
            assert (await jump_start.stop(session)).state == "stopped"
        assert await _queued(sessions) == []
    assert len(await _jobs(sessions, "taste_seed")) == 1


async def test_a_staged_set_that_cannot_be_used_refuses_no_start(sessions: Sessions) -> None:
    """Not even of a library that would be enough: the seed cannot build from that set."""
    await _library(sessions, 20, posters=TARGET)
    seed.SeedPaths.from_settings().staged_dir.mkdir(parents=True)
    found = await _start(sessions, True)
    assert (found.state, found.library_posters) == ("active", TARGET)
    assert len(await _jobs(sessions, "taste_seed", "queued")) == 1


async def test_a_read_that_made_nothing_is_not_queued_again(sessions: Sessions) -> None:
    await _library(sessions, 20, posters=2)
    await _start(sessions, True)
    await _end_read(sessions, "succeeded")
    found = await _start(sessions, True)
    assert found.problem is None
    assert len(await _jobs(sessions, "taste_seed")) == 1


async def test_hand_picked_with_no_library_poster_is_refused(sessions: Sessions) -> None:
    await _library(sessions, 10)
    with pytest.raises(jump_start.JumpStartRefusedError, match="^Not started: No posters named"):
        await _start(sessions, True)


# ── What tops the queue up ────────────────────────────────────────────────


async def test_a_choice_a_dismissal_and_an_undo_keep_the_number_in_play(
    sessions: Sessions,
) -> None:
    await _library(sessions, 30)
    await _start(sessions)
    first = await _run_next(sessions, "succeed")
    second = await _run_next(sessions, "succeed")
    assert len(await _queued(sessions)) == IN_PLAY - 2  # both await review: still in play

    # One chosen: four are missing, five are kept in play, and five are.
    chosen = await _answer(sessions, first, "select")
    assert len(await _queued(sessions)) == IN_PLAY - 2
    # One dismissed: its place is taken by another movie.
    await _answer(sessions, second, "dismiss")
    queued = await _queued(sessions)
    assert len(queued) == IN_PLAY - 1 and not {first, second} & set(queued)
    # The choice undone: that movie awaits review again, so nothing is short.
    async with sessions() as session:
        await review.revoke(session, event_id=chosen)
        assert (await jump_start.status(session)).liked == 0
    assert await _queued(sessions) == queued


async def test_the_answer_that_reaches_the_target_queues_the_build_and_no_run(
    sessions: Sessions, installation: Path
) -> None:
    movies = await _library(sessions, 30)
    async with sessions() as session:
        await _like(session, movies[: TARGET - 1])
    await _start(sessions)
    assert len(await _queued(sessions)) == 2
    await _answer(sessions, await _run_next(sessions, "succeed"), "select")

    assert len(await _jobs(sessions, "taste_rebuild", "queued")) == 1
    assert len(await _queued(sessions)) == 1
    async with sessions() as session:
        found = await jump_start.status(session)
        assert (found.phase, found.liked, found.locked) == ("building", TARGET, True)
        installation.write_bytes(b"a profile")
        assert (await jump_start.status(session)).phase == "ready"


async def test_a_failed_run_is_replaced_and_a_cancelled_one_is_not(sessions: Sessions) -> None:
    await _library(sessions, 30)
    await _start(sessions)

    failed = await _run_next(sessions, "failed")
    queued = await _queued(sessions)
    assert len(queued) == IN_PLAY and failed not in queued
    assert len((await _state(sessions)).batches) == 2

    await _run_next(sessions, "cancelled")
    assert len(await _queued(sessions)) == IN_PLAY - 1
    # Whoever cancels the whole batch in Activity is not answered with new runs either.
    async with sessions() as session:
        await queue.request_cancel(session, (await _state(sessions)).batches[0])
    assert len(await _queued(sessions)) == 1


@pytest.mark.parametrize("ending", ["skipped", "failed", "cancelled", "cancelled while queued"])
async def test_a_build_that_ends_without_a_profile_tops_the_queue_up(
    sessions: Sessions, ending: str
) -> None:
    """While a build is queued nothing is; what called for a run meanwhile is not lost."""
    await _library(sessions, 30)
    await _start(sessions)
    async with sessions() as session:
        build, _ = await add_rebuild(session, "a" * 64)
        await session.commit()
    async with sessions() as session:
        await queue.request_cancel(session, (await _jobs(sessions, "poster_run"))[0].id)
        assert await jump_start.top_up(session) is None
        assert len(await _queued(sessions)) == IN_PLAY - 1
        if ending == "cancelled while queued":
            await queue.request_cancel(session, build.id)
        else:
            assert (await _claim(sessions)).id == build.id
            if ending == "skipped":
                await queue.succeed(session, build.id, {"skipped": "Liked posters: 4 of 5"})
            elif ending == "failed":
                await queue.fail(session, build.id, "The GPU process stopped", permanent=True)
            else:
                await queue.mark_cancelled(session, build.id, "Canceled")
    assert len(await _queued(sessions)) == IN_PLAY


async def test_a_run_with_attempts_left_is_not_replaced(sessions: Sessions) -> None:
    await _library(sessions, 30)
    await _start(sessions)
    job = await _claim(sessions)
    async with sessions() as session:
        assert await queue.fail(session, job.id, "The share did not answer") == "queued"
    assert len(await _queued(sessions)) == IN_PLAY


async def test_a_sync_that_succeeds_picks_new_movies_up(sessions: Sessions) -> None:
    await _library(sessions, 2)
    await _start(sessions)
    assert len(await _queued(sessions)) == 2
    async with sessions() as session:
        await queue.enqueue(session, next(k for k in KINDS if k.name == "library_sync"))
        for n in range(100, 110):
            session.add(
                Movie(
                    radarr_id=n,
                    title=f"New {n}",
                    sort_title=f"new {n}",
                    radarr_path=f"/radarr/New {n}",
                    has_file=True,
                    tmdb_id=n,
                    tmdb_enriched_at=NOW,
                    last_seen_at=NOW,
                )
            )
        await session.commit()
        sync = await queue.claim(session, ["network"])
        assert sync is not None
        await queue.succeed(session, sync.id, {"ok": True})
    assert len(await _queued(sessions)) == IN_PLAY


async def test_an_orphaned_run_that_failed_is_replaced(sessions: Sessions) -> None:
    await _library(sessions, 30)
    await _start(sessions)
    job = await _claim(sessions)
    async with sessions() as session:
        (await session.get_one(Job, job.id)).attempt = 2
        await session.commit()
        await queue.recover_orphans(session)
    assert len(await _queued(sessions)) == IN_PLAY
    assert [j.id for j in await _jobs(sessions, "poster_run", "failed")] == [job.id]


async def test_two_top_ups_at_once_queue_once(sessions: Sessions) -> None:
    await _library(sessions, 30)
    async with sessions() as session:
        await state_of.write(session, state_of.State("active"))
        await app_settings.save(session, {"run_type": "unranked"})

    async def top_up() -> Job | None:
        async with sessions() as session:
            return await jump_start.top_up(session)

    found = await asyncio.gather(*(top_up() for _ in range(4)))

    assert len([job for job in found if job is not None]) == 1
    assert len(await _queued(sessions)) == IN_PLAY


@pytest.mark.parametrize("state", ["off", "stopped", "complete"])
async def test_nothing_is_queued_unless_it_is_active(sessions: Sessions, state: Any) -> None:
    await _library(sessions, 10)
    async with sessions() as session:
        if state != "off":
            await state_of.write(session, state_of.State(state))
            await session.commit()
        assert await jump_start.top_up(session) is None
    assert await _jobs(sessions, "batch") == []


async def test_with_no_movie_left_no_empty_batch_is_queued(sessions: Sessions) -> None:
    await _library(sessions, 2)
    await _start(sessions)
    async with sessions() as session:
        assert await jump_start.top_up(session) is None
        assert (await jump_start.status(session)).available == 0
    assert len(await _jobs(sessions, "batch")) == 1


async def test_a_top_up_that_fails_does_not_fail_what_it_followed(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    await _library(sessions, 30)
    await _start(sessions)
    movie = await _run_next(sessions, "succeed")

    async def broken(*_args: object, **_kwargs: object) -> list[int]:
        raise RuntimeError("no movies today")

    monkeypatch.setattr(state_of, "draw", broken)
    event = await _answer(sessions, movie, "dismiss")
    async with sessions() as session:
        assert await session.get(PreferenceEvent, event) is not None
    job = await _claim(sessions)
    async with sessions() as session:
        assert await queue.fail(session, job.id, "no", permanent=True) == "failed"
    assert "no runs queued: RuntimeError: no movies today" in caplog.text


# ── The brake ─────────────────────────────────────────────────────────────


async def test_five_failures_stop_the_replacements_and_a_probe_reopens_the_queue(
    sessions: Sessions,
) -> None:
    await _library(sessions, 40)
    await _start(sessions)
    for _ in range(4):
        await _run_next(sessions, "failed")
        assert len(await _queued(sessions)) == IN_PLAY
    # From the fifth on, a failure is not replaced.
    for left in range(IN_PLAY - 1, -1, -1):
        await _run_next(sessions, "failed")
        assert len(await _queued(sessions)) == left
    async with sessions() as session:
        assert (await jump_start.status(session)).problem == state_of.Problem(
            "runs", "Runs: Not queued: Newest 5 runs failed"
        )

    # Starting again tries one run, and only one however often it is asked.
    assert (await _start(sessions)).problem is None
    await _start(sessions)
    assert len(await _queued(sessions)) == 1
    # It fails: held again. The next one completes, and the queue fills up at once.
    await _run_next(sessions, "failed")
    assert await _queued(sessions) == []
    await _start(sessions)
    await _run_next(sessions, "succeed")
    assert len(await _queued(sessions)) == IN_PLAY - 1


async def test_an_answer_probes_while_the_runs_are_held(sessions: Sessions) -> None:
    await _library(sessions, 40)
    await _start(sessions)
    movie = await _run_next(sessions, "succeed")
    while await _queued(sessions):
        await _run_next(sessions, "failed")

    event = await _answer(sessions, movie, "dismiss")
    assert len(await _queued(sessions)) == 1
    # Not a second one while the first waits.
    async with sessions() as session:
        await review.revoke(session, event_id=event)
    assert len(await _queued(sessions)) == 1


async def test_a_first_start_after_failed_runs_tries_one(sessions: Sessions) -> None:
    await _library(sessions, 10)
    await _fail_runs(sessions, 5)
    await _start(sessions)
    assert len(await _queued(sessions)) == 1


# ── Stopping ──────────────────────────────────────────────────────────────


async def test_stop_cancels_only_the_runs_jump_start_queued(sessions: Sessions) -> None:
    movies = await _library(sessions, 30)
    await _start(sessions)
    waiting = await _run_next(sessions, "succeed")
    running = await _claim(sessions)
    being_run = {*await _queued(sessions), waiting, running.payload["movie_id"]}
    by_hand, batched, *_ = [movie for movie in movies if movie not in being_run]
    async with sessions() as session:
        await enqueue_run(session, by_hand)
        await enqueue_runs(session, [batched], payload={})
        found = await jump_start.stop(session)

    assert (found.state, found.phase, found.locked) == ("stopped", None, False)
    assert await _queued(sessions) == [by_hand, batched]
    async with sessions() as session:
        assert await app_settings.read(session, "run_type") == "unranked"
        still = await session.get_one(Job, running.id)
        assert (still.state, still.cancel_requested) == ("running", False)
    # The run in progress finishes, awaits review, and brings no new one.
    async with sessions() as session:
        await _record_run(session, running, "completed")
        await queue.succeed(session, running.id, {})
    assert await _queued(sessions) == [by_hand, batched]
    (batch_id,) = (await _state(sessions)).batches
    async with sessions() as session:
        parent = await session.get_one(Job, batch_id)
        assert parent.state == "cancelled"
        waiting_now = await session.scalar(
            select(func.count()).select_from(PosterRun).where(PosterRun.state == "completed")
        )
        assert waiting_now == 2
        with pytest.raises(
            jump_start.JumpStartRefusedError, match="^Not stopped: Jump start is not active$"
        ):
            await jump_start.stop(session)


async def test_stop_cancels_a_queued_read_and_a_start_queues_it_again(
    sessions: Sessions,
) -> None:
    await _library(sessions, 20, posters=2)
    await _start(sessions, True)
    async with sessions() as session:
        await jump_start.stop(session)
    (read,) = await _jobs(sessions, "taste_seed")
    assert read.state == "cancelled" and await _queued(sessions) == []

    assert (await _start(sessions)).problem is None
    assert [job.state for job in await _jobs(sessions, "taste_seed")] == ["cancelled", "queued"]

    # One that has begun finishes, and what it read stays.
    running = await _claim(sessions)
    async with sessions() as session:
        await jump_start.stop(session)
    async with sessions() as session:
        still = await session.get_one(Job, running.id)
        assert (still.state, still.cancel_requested) == ("running", False)


async def test_stop_leaves_a_full_seed_alone(sessions: Sessions) -> None:
    await _library(sessions, 20, posters=2)
    await _start(sessions, False)
    async with sessions() as session:
        full, _ = await taste_seed.add_seed(session)
        await session.commit()
        await jump_start.stop(session)
    assert [job.state for job in await _jobs(sessions, "taste_seed")] == ["queued"]


async def test_a_batch_that_was_stopped_can_still_be_cancelled(sessions: Sessions) -> None:
    await _library(sessions, 20)
    await _start(sessions)
    running = await _claim(sessions)
    async with sessions() as session:
        await jump_start.stop(session)
        await queue.request_cancel(session, (await _state(sessions)).batches[0])
        assert (await session.get_one(Job, running.id, populate_existing=True)).cancel_requested


async def test_start_goes_on_where_it_stopped(sessions: Sessions) -> None:
    movies = await _library(sessions, 30, posters=1)
    await _start(sessions, False)
    waiting = await _run_next(sessions, "succeed")
    async with sessions() as session:
        await jump_start.stop(session)
        # Run type can be changed again while it is stopped.
        await jump_start.before_run_type(session, "ranked")
        await app_settings.save(session, {"run_type": "ranked"})

    found = await _start(sessions)

    assert (found.state, found.hand_picked) == ("active", False)
    queued = await _queued(sessions)
    assert len(queued) == IN_PLAY - 1 and waiting not in queued and set(queued) < set(movies)
    async with sessions() as session:
        assert await app_settings.read(session, "run_type") == "unranked"


async def test_once_the_profile_is_built_there_is_nothing_to_stop(
    sessions: Sessions, installation: Path
) -> None:
    await _library(sessions, 10)
    await _start(sessions)
    installation.write_bytes(b"a profile")
    async with sessions() as session:
        with pytest.raises(
            jump_start.JumpStartRefusedError, match="^Not stopped: A taste profile exists$"
        ):
            await jump_start.stop(session)
    assert (await _state(sessions)).active


# ── Ending it ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("run_type", ["ranked", "unranked"])
async def test_finish_saves_the_run_type_and_ends_it(
    sessions: Sessions, installation: Path, run_type: str
) -> None:
    await _library(sessions, 10)
    async with sessions() as session:
        with pytest.raises(
            jump_start.JumpStartRefusedError, match="^Not saved: The taste profile is not built$"
        ):
            await jump_start.finish(session, run_type)
    await _start(sessions)
    installation.write_bytes(b"a profile")

    async with sessions() as session:
        found = await jump_start.finish(session, run_type)
        assert (found.state, found.phase, found.locked) == ("complete", None, False)
        assert await app_settings.read(session, "run_type") == run_type
        with pytest.raises(
            jump_start.JumpStartRefusedError, match="^Not saved: Jump start is not active$"
        ):
            await jump_start.finish(session, run_type)


async def test_run_type_is_held_until_the_profile_is_built(
    sessions: Sessions, installation: Path
) -> None:
    await _library(sessions, 10)
    async with sessions() as session:
        await jump_start.before_run_type(session, "ranked")  # never started: not held
        await session.commit()
    await _start(sessions)
    async with sessions() as session:
        with pytest.raises(
            jump_start.RunTypeLockedError,
            match="^Run type: Locked to Unranked until jump start is complete$",
        ):
            await jump_start.before_run_type(session, "ranked")
        await session.rollback()
        await jump_start.before_run_type(session, "unranked")
        await session.commit()
    assert (await _state(sessions)).active

    installation.write_bytes(b"a profile")
    async with sessions() as session:
        await jump_start.before_run_type(session, "unranked")
        await session.commit()
    assert (await _state(sessions)).state == "complete"
