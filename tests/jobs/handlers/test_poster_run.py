"""The poster_run handler against a real PostgreSQL server, with a fake GPU child."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee.artwork import large, runs
from marquee.cancellation import JobCancelledError
from marquee.config import settings
from marquee.db import engine as db_engine_module
from marquee.db.engine import create_session_factory
from marquee.db.models import Job, Movie, PosterRun, RunCandidate
from marquee.integrations.sources.candidate import SourceRef
from marquee.jobs.handlers import poster_run as handler
from marquee.jobs.registry import JobContext, PermanentJobError
from marquee.library import app_settings, engine_settings

pytestmark = pytest.mark.db

LEDGER = [
    {
        "orig_filename": "a.jpg",
        "stage_reached": "ranked",
        "gate_decision": "passed",
        "rank": 1,
        "final_score": 0.9,
        "stack_rank": 1,
        "stack_label": "A",
    },
    {"orig_filename": "b.jpg", "stage_reached": "ocr", "rejection_reason": "text_heavy"},
]


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
def _test_database(database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The handler builds its own engine; point it at the test database."""
    real = db_engine_module.create_engine
    monkeypatch.setattr(handler, "create_engine", lambda url=None: real(database_url))


@pytest.fixture(autouse=True)
def tmdb_token(monkeypatch: pytest.MonkeyPatch) -> str:
    """TMDB's starting value; the first run imports it into the connections table."""
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "TMDB_READ_ACCESS_TOKEN", SecretStr("tmdb-token-for-runs"))
    return "tmdb-token-for-runs"


@pytest.fixture(autouse=True)
def large_copies(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, list[str]]]:
    """No test here reaches TMDB: the fetch of large copies is recorded instead."""
    calls: list[tuple[str, list[str]]] = []

    async def fake_fetch(
        run_folder: str,
        sources: list[SourceRef],
        *,
        source_cache: Path | None = None,
        proxy: object = None,
    ) -> large.LargeCopies:
        names = [source.source_file for source in sources]
        calls.append((run_folder, names))
        return large.LargeCopies(saved=names)

    monkeypatch.setattr(large, "fetch_large", fake_fetch)
    return calls


async def _movie(sessions: async_sessionmaker[AsyncSession], **values: Any) -> int:
    now = datetime.now(UTC)
    defaults: dict[str, Any] = {
        "radarr_id": 1,
        "title": "Die Hard",
        "sort_title": "die hard",
        "radarr_path": "/radarr/movies/Die Hard (1988)",
        "has_file": True,
        "tmdb_id": 562,
        "director": "John McTiernan",
        "production_companies": ["Gordon Company"],
        "tmdb_titles": {"original_title": "Die Hard", "alternative_titles": []},
        "tagline": "Twelve terrorists.",
        "tmdb_enriched_at": now,
        "last_seen_at": now,
    }
    async with sessions() as session:
        movie = Movie(**{**defaults, **values})
        session.add(movie)
        await session.commit()
        return movie.id


async def _job(sessions: async_sessionmaker[AsyncSession], job_id: int, **values: Any) -> int:
    async with sessions() as session:
        session.add(Job(id=job_id, kind="poster_run", job_class="gpu", state="running", **values))
        await session.commit()
    return job_id


def _context(job_id: int, payload: dict, gpu: Any) -> JobContext:
    return JobContext(job_id, payload, threading.Event(), lambda *_: None, gpu_runner=gpu)


def _fake_child(
    calls: list[dict],
    *,
    pick: str | None = "a.jpg",
    ledger: list[dict] | None = None,
    stages: bool = False,
) -> Any:
    """A child that leaves what the engine leaves; with ``stages``, also its stage folders
    (copies of the downloads), its log, a ``large/`` folder, and a folder no rule names."""

    async def gpu(function: str, payload: dict) -> dict:
        assert function == handler.CHILD_FUNCTION
        calls.append(payload)
        folder = settings.runs_dir / payload["run_folder"]
        folder.mkdir(parents=True)
        (folder / "a.jpg").write_bytes(b"poster a")
        (folder / "b.jpg").write_bytes(b"poster b")
        if stages:
            (folder / "pipeline.log").write_text("log")
            for name in ("large", "notes", *runs.STAGE_FOLDERS):
                (folder / name).mkdir()
                (folder / name / "a.jpg").write_bytes(b"poster a")
        (folder / runs.RUN_ARCHIVE).write_text(
            json.dumps({"diagnostic_ledger": {"candidates": LEDGER if ledger is None else ledger}})
        )
        return {
            "status": "completed",
            "counts": {"posters_found": 2, "ranked": 1},
            "stages": [{"stage": "fetch", "survivors": 2, "seconds": 0.1}],
            "scorer": "weighted",
            "engine_run_id": "f" * 32,
            "ai_model": "clip-vit-b-32",
            "profile_sha256": "c" * 64,
            "pick_file": pick,
        }

    return gpu


async def test_movies_being_run_are_those_with_a_product_run_queued_or_running(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    queued = await _movie(sessions, radarr_id=1, title="A", sort_title="a")
    running = await _movie(sessions, radarr_id=2, title="B", sort_title="b")
    masked = await _movie(sessions, radarr_id=3, title="C", sort_title="c")
    ended = await _movie(sessions, radarr_id=4, title="D", sort_title="d")
    async with sessions() as session:
        session.add_all(
            [
                Job(
                    kind="poster_run", job_class="gpu", state="queued", payload={"movie_id": queued}
                ),
                Job(
                    kind="poster_run",
                    job_class="gpu",
                    state="running",
                    payload={"movie_id": running},
                ),
                Job(
                    kind="poster_run_masked",
                    job_class="gpu",
                    state="running",
                    payload={"movie_id": masked},
                ),
                *[
                    Job(
                        kind="poster_run", job_class="gpu", state=state, payload={"movie_id": ended}
                    )
                    for state in ("succeeded", "failed", "cancelled")
                ],
            ]
        )
        await session.commit()
        assert await handler.movies_being_run(session) == {queued, running}


async def test_a_saved_proxy_reaches_the_child_and_the_large_copies(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.library import proxy_settings

    async with sessions() as session:
        await proxy_settings.save(
            session,
            {"proxy_enabled": True, "proxy_host": "proxy.example.com", "proxy_port": 3128},
            "proxy-pass-7781",
        )
    proxies: list[object] = []

    async def fake_fetch(run_folder: str, sources: list[SourceRef], **options: Any) -> Any:
        proxies.append(options.get("proxy"))
        return large.LargeCopies(saved=[source.source_file for source in sources])

    monkeypatch.setattr(large, "fetch_large", fake_fetch)
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 30)
    calls: list[dict] = []
    await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child(calls)))
    (payload,) = calls
    assert payload["proxy"] == {
        "kind": "http",
        "host": "proxy.example.com",
        "port": 3128,
        "username": None,
        "password": "proxy-pass-7781",
        "ignored": [],
        "bypass_local": True,
    }
    (proxy,) = proxies
    assert proxy is not None and proxy.url == "http://proxy.example.com:3128"
    # The job's stored payload never holds it.
    async with sessions() as session:
        stored = await session.get(Job, job_id)
        assert stored is not None and "proxy" not in stored.payload


async def test_a_run_leaves_its_record_candidates_and_pick(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 30)
    calls: list[dict] = []

    result = await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child(calls)))

    (payload,) = calls
    assert payload == {
        "run_folder": result["run_folder"],
        "tmdb_token": "tmdb-token-for-runs",
        "movie_id": movie_id,
        "title": "Die Hard",
        "tmdb_id": 562,
        "director": "John McTiernan",
        "production_companies": ["Gordon Company"],
        "tagline": "Twelve terrorists.",
        "tmdb_titles": {"original_title": "Die Hard", "alternative_titles": []},
        # No profile is registered in this test, so there is nothing to name, and no residual.
        "profile": None,
        "residual": None,
        # Nothing saved on the Settings page: the starting values, and no text mode.
        "engine": engine_settings.payload_of({}),
        # Both optional sources are on by default; fanart.tv has no key in this test.
        "sources": {
            "fanart": {"enabled": False, "reason": "No project key"},
            "mediux": {"enabled": True},
        },
        "source_cache": f"{int(result['run_folder'][:8]):08d}",
        # Run diagnostics are off unless the General tab or DEBUG turns them on.
        "run_diagnostics": False,
        # No outbound proxy is saved.
        "proxy": None,
    }
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
        assert run is not None and run.state == "completed"
        assert result["run_folder"] == run.run_folder == f"{run.id:08d}-die-hard"
        pick = await runs.pick_of(session, run.id)
        assert pick is not None and pick.source_file == "a.jpg"
    assert result["pick"] == {
        "candidate_id": pick.id,
        "rank": 1,
        "stack": "1A",
        "score": 0.9,
        "file": "a.jpg",
    }
    assert result["ranked_total"] == 1 and result["status"] == "completed"


async def test_a_run_fetches_a_large_copy_of_each_ranked_poster(
    sessions: async_sessionmaker[AsyncSession], large_copies: list[tuple[str, list[str]]]
) -> None:
    """Only what was ranked and downloaded: ``b.jpg`` stopped at the text gate."""
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 33)

    result = await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child([])))

    assert large_copies == [(result["run_folder"], ["a.jpg"])]
    assert result["large"] == {"saved": 1, "failed": 0}


async def test_a_run_with_no_ranked_poster_fetches_nothing(
    sessions: async_sessionmaker[AsyncSession], large_copies: list[tuple[str, list[str]]]
) -> None:
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 34)

    result = await handler.poster_run(
        _context(job_id, {"movie_id": movie_id}, _fake_child([], pick=None, ledger=[LEDGER[1]]))
    )

    assert large_copies == [] and result["large"] is None
    assert result["status"] == "completed"


async def test_failing_to_fetch_large_copies_never_fails_the_run(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(run_folder: str, source_files: list[str]) -> large.LargeCopies:
        raise RuntimeError("TMDB is away")

    monkeypatch.setattr(large, "fetch_large", broken)
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 35)

    result = await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child([])))

    assert result["large"] == {"saved": 0, "failed": 1}
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
    assert run is not None and run.state == "completed"


KEPT = ["a.jpg", "b.jpg", "large", "notes", "pipeline.log", runs.RUN_ARCHIVE]


def _listing(run_folder: str) -> list[str]:
    return sorted(path.name for path in (settings.runs_dir / run_folder).iterdir())


async def test_a_recorded_run_drops_its_stage_folders_and_keeps_the_rest(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 36)

    result = await handler.poster_run(
        _context(job_id, {"movie_id": movie_id}, _fake_child([], stages=True))
    )

    assert _listing(result["run_folder"]) == sorted(KEPT)
    folder = settings.runs_dir / result["run_folder"]
    assert (folder / "large" / "a.jpg").read_bytes() == b"poster a"
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
        assert run is not None and run.state == "completed"
        assert await session.scalar(select(func.count()).select_from(RunCandidate)) == 2


async def test_failing_to_drop_stage_folders_never_fails_the_run(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(name: str, runs_dir: Any = None) -> list[str]:
        raise OSError("the disk said no")

    monkeypatch.setattr(runs, "remove_stage_folders", broken)
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 37)

    result = await handler.poster_run(
        _context(job_id, {"movie_id": movie_id}, _fake_child([], stages=True))
    )

    assert result["status"] == "completed" and result["large"] == {"saved": 1, "failed": 0}
    assert set(runs.STAGE_FOLDERS) <= set(_listing(result["run_folder"]))
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
    assert run is not None and run.state == "completed"


async def test_a_link_in_place_of_a_stage_folder_is_left(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Any
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.jpg").write_bytes(b"not the run's")
    plain = _fake_child([], stages=True)

    async def linked(function: str, payload: dict) -> dict:
        answer = await plain(function, payload)
        folder = settings.runs_dir / payload["run_folder"]
        (folder / "gated" / "a.jpg").unlink()
        (folder / "gated").rmdir()
        (folder / "gated").symlink_to(outside)
        return answer

    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 38)

    result = await handler.poster_run(_context(job_id, {"movie_id": movie_id}, linked))

    assert _listing(result["run_folder"]) == sorted([*KEPT, "gated"])
    assert (settings.runs_dir / result["run_folder"] / "gated").is_symlink()
    assert (outside / "keep.jpg").read_bytes() == b"not the run's"


async def test_a_run_that_ends_without_an_answer_deletes_no_older_run(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    """Only an answer replaces older runs: a new run that completes, fails, or is
    cancelled leaves the run before it as it was."""
    movie_id = await _movie(sessions)
    older = await handler.poster_run(
        _context(await _job(sessions, 50), {"movie_id": movie_id}, _fake_child([]))
    )

    async def broken(function: str, payload: dict) -> None:
        (settings.runs_dir / payload["run_folder"]).mkdir(parents=True)
        raise RuntimeError("TMDB: 503 Service Unavailable")

    async def cancelled(function: str, payload: dict) -> None:
        raise JobCancelledError("asked to stop")

    await handler.poster_run(
        _context(await _job(sessions, 51), {"movie_id": movie_id}, _fake_child([]))
    )
    with pytest.raises(RuntimeError):
        await handler.poster_run(_context(await _job(sessions, 52), {"movie_id": movie_id}, broken))
    await _job(sessions, 53, cancel_requested=True)
    with pytest.raises(JobCancelledError):
        await handler.poster_run(_context(53, {"movie_id": movie_id}, cancelled))

    async with sessions() as session:
        states = dict((await session.execute(select(PosterRun.id, PosterRun.state))).all())
    assert states[older["run_id"]] == "completed"
    assert sorted(states.values()) == ["cancelled", "completed", "completed", "failed"]
    assert (settings.runs_dir / older["run_folder"] / "a.jpg").is_file()


async def test_a_second_attempt_drops_the_stage_folders_again(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 39)
    first = await handler.poster_run(
        _context(job_id, {"movie_id": movie_id}, _fake_child([], stages=True))
    )
    async with sessions() as session:
        await session.execute(text("update poster_runs set state = 'running'"))
        await session.commit()

    second = await handler.poster_run(
        _context(job_id, {"movie_id": movie_id}, _fake_child([], stages=True))
    )

    assert second["run_folder"] == first["run_folder"]
    assert _listing(second["run_folder"]) == sorted(KEPT)


async def test_a_second_attempt_reuses_the_row_and_folder_name(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 31)
    first = await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child([])))
    async with sessions() as session:
        await session.execute(text("update poster_runs set state = 'running'"))
        await session.commit()

    second = await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child([])))

    assert second["run_id"] == first["run_id"]
    assert second["run_folder"] == first["run_folder"]
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(PosterRun)) == 1
        assert await session.scalar(select(func.count()).select_from(RunCandidate)) == 2


async def test_a_completed_run_is_never_run_again(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker killed between completing the run and finishing the job: the next attempt
    returns the recorded result and changes nothing (no candidate deleted, no folder
    removed, the child not called, no second policy deploy)."""
    monkeypatch.setattr(settings, "DEPLOY_POLICY", "all")
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 32)
    calls: list[dict] = []
    first = await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child(calls)))
    assert first["deploy"]["queued"] is True
    folder = settings.runs_dir / first["run_folder"]
    (folder / "feedback-was-here").write_text("kept")
    async with sessions() as session:
        before = list(await session.scalars(select(RunCandidate.id).order_by(RunCandidate.id)))
        # The policy's deploy ran meanwhile, so its dedupe key is free again.
        await session.execute(
            text("update jobs set state = 'succeeded' where kind = 'poster_deploy'")
        )
        await session.commit()

    again = await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child(calls)))

    assert len(calls) == 1
    assert again["already_completed"] is True
    assert again["run_id"] == first["run_id"] and again["run_folder"] == first["run_folder"]
    assert again["pick"] == first["pick"]
    assert again["ranked"] == first["ranked"] and again["ranked_total"] == first["ranked_total"]
    assert again["deploy"] is None and again["large"] is None
    assert (folder / "feedback-was-here").read_text() == "kept"
    async with sessions() as session:
        after = list(await session.scalars(select(RunCandidate.id).order_by(RunCandidate.id)))
        deploys = await session.scalar(
            select(func.count()).select_from(Job).where(Job.kind == "poster_deploy")
        )
        run = await runs.get_run(session, first["run_id"])
    assert after == before
    assert deploys == 1
    assert run is not None and run.state == "completed"


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"has_file": False}, "has no movie file"),
        ({"tmdb_enriched_at": None}, "no TMDB details"),
        ({"is_present": False}, "no longer in Radarr"),
    ],
)
async def test_an_ineligible_movie_fails_for_good_without_a_run(
    sessions: async_sessionmaker[AsyncSession], values: dict, message: str
) -> None:
    movie_id = await _movie(sessions, **values)
    job_id = await _job(sessions, 32)

    with pytest.raises(PermanentJobError, match=message):
        await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child([])))
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(PosterRun)) == 0


@pytest.mark.parametrize("payload", [{}, {"movie_id": "1"}, {"movie_id": True}, {"movie_id": 0}])
async def test_a_bad_payload_fails_for_good(payload: dict) -> None:
    with pytest.raises(PermanentJobError, match="movie_id"):
        await handler.poster_run(_context(1, payload, _fake_child([])))


async def test_an_unknown_movie_fails_for_good(sessions: async_sessionmaker[AsyncSession]) -> None:
    with pytest.raises(PermanentJobError, match="Movie not found"):
        await handler.poster_run(_context(1, {"movie_id": 999}, _fake_child([])))


async def test_a_child_failure_fails_the_run_and_keeps_its_folder(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 33)

    async def broken(function: str, payload: dict) -> None:
        (settings.runs_dir / payload["run_folder"]).mkdir(parents=True)
        raise RuntimeError("TMDB: 503 Service Unavailable\nmore")

    with pytest.raises(RuntimeError):
        await handler.poster_run(_context(job_id, {"movie_id": movie_id}, broken))
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
    assert run is not None and run.state == "failed"
    assert run.error == "Unexpected error (TMDB: 503 Service Unavailable)"
    assert (settings.runs_dir / run.run_folder).is_dir()


async def test_a_cancel_that_was_asked_cancels_the_run_and_removes_its_folder(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 34, cancel_requested=True)

    async def cancelled(function: str, payload: dict) -> None:
        (settings.runs_dir / payload["run_folder"]).mkdir(parents=True)
        raise JobCancelledError("poster pipeline cancelled")

    with pytest.raises(JobCancelledError):
        await handler.poster_run(_context(job_id, {"movie_id": movie_id}, cancelled))
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
    assert run is not None and run.state == "cancelled"
    assert not (settings.runs_dir / run.run_folder).exists()


async def test_a_stopping_worker_leaves_the_run_for_the_next_attempt(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 35)  # no cancel asked: the worker is stopping

    async def stopped(function: str, payload: dict) -> None:
        (settings.runs_dir / payload["run_folder"]).mkdir(parents=True)
        raise JobCancelledError("poster pipeline cancelled")

    with pytest.raises(JobCancelledError):
        await handler.poster_run(_context(job_id, {"movie_id": movie_id}, stopped))
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
    assert run is not None and run.state == "running"


async def test_a_timeout_fails_the_run(sessions: async_sessionmaker[AsyncSession]) -> None:
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 36)

    async def slow(function: str, payload: dict) -> None:
        await asyncio.sleep(30)

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.2):
            await handler.poster_run(_context(job_id, {"movie_id": movie_id}, slow))
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
    assert run is not None and run.state == "failed" and run.error == handler.STOPPED


async def test_a_batch_leaves_out_movies_with_an_active_run(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    first = await _movie(sessions)
    second = await _movie(sessions, radarr_id=2, title="Heat", sort_title="heat")
    async with sessions() as session:
        active, created = await handler.enqueue_run(session, first)
        again, created_again = await handler.enqueue_run(session, first)
        assert created and not created_again and again.id == active.id
        parent, children, found = await handler.enqueue_scope(session, "all")
    assert found == 2
    assert [c.payload for c in children] == [{"movie_id": second}]
    assert parent.payload == {"scope": "all", "movies": 2}


# ── Masked runs ───────────────────────────────────────────────────────────

PROFILE_SHA = "9" * 64


async def _taste(sessions: async_sessionmaker[AsyncSession], movie_id: int) -> dict[str, int]:
    """An active profile and the movie's exemplars: a positive, a negative, and an ended one."""
    from marquee.db.models import Exemplar, TasteProfile

    async with sessions() as session:
        profile = TasteProfile(
            sha256=PROFILE_SHA,
            revision="b" * 64,
            source="seed",
            positives=1,
            negatives=1,
            positive_movie_ids=[movie_id],
            file_name=f"{PROFILE_SHA}.npz",
            is_active=True,
        )
        positive = Exemplar(
            movie_id=movie_id,
            polarity="positive",
            weight=1.0,
            source="seed",
            state="active",
            sha256="1" * 64,
            file_name=f"{'1' * 64}.png",
            staged_name="Die Hard (1988).png",
        )
        negative = Exemplar(
            movie_id=movie_id,
            polarity="negative",
            weight=1.0,
            source="seed",
            state="active",
            sha256="2" * 64,
            file_name=f"{'2' * 64}.jpg",
        )
        ended = Exemplar(
            movie_id=movie_id,
            polarity="positive",
            weight=1.0,
            source="seed",
            state="superseded",
            ended_at=datetime.now(UTC),
            sha256="3" * 64,
            file_name=f"{'3' * 64}.png",
            staged_name="Die Hard (1988).jpg",
        )
        session.add_all([profile, positive, negative, ended])
        await session.commit()
        return {"profile": profile.id, "positive": positive.id}


async def _masked_job(sessions: async_sessionmaker[AsyncSession], job_id: int) -> int:
    async with sessions() as session:
        session.add(Job(id=job_id, kind="poster_run_masked", job_class="gpu", state="running"))
        await session.commit()
    return job_id


async def test_a_masked_run_leaves_out_the_movies_exemplars_and_is_recorded_as_one(
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    large_copies: list[tuple[str, list[str]]],
) -> None:
    movie_id = await _movie(sessions)
    taste = await _taste(sessions, movie_id)
    monkeypatch.setattr(settings, "DEPLOY_POLICY", "all")
    calls: list[dict] = []
    job_id = await _masked_job(sessions, 40)

    result = await handler.masked_run(_context(job_id, {"movie_id": movie_id}, _fake_child(calls)))

    (payload,) = calls
    assert payload["mask"] == {
        "positives": ["Die Hard (1988).png"],
        "negatives": [f"{'2' * 64}.jpg"],
    }
    assert payload["profile"] == {
        "id": taste["profile"],
        "sha256": PROFILE_SHA,
        "file_name": f"{PROFILE_SHA}.npz",
    }
    assert payload["residual"] is None
    assert result["masked"] is True and result["deploy"] is None
    assert large_copies == [] and result["large"] is None  # nobody looks closely at these
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
        assert run is not None and run.masked and run.state == "completed"
        writes = await session.scalar(
            select(func.count()).select_from(Job).where(Job.kind == "poster_deploy")
        )
    assert writes == 0  # the deploy policy never acts on a masked run


@pytest.mark.parametrize(
    ("ending", "signal", "reason"),
    [
        ("cancelled", True, "Canceled"),  # canceled on the page
        ("stopped", True, "Canceled"),  # the worker gave up waiting for it to stop
        ("limit", False, "Timed out after 0.2 s"),  # the job's time limit
    ],
)
async def test_an_evaluation_records_why_a_blind_run_ended(
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    ending: str,
    signal: bool,
    reason: str,
) -> None:
    movie_id = await _movie(sessions)
    await _taste(sessions, movie_id)
    job_id = await _masked_job(sessions, 47)
    async with sessions() as session:
        job = await session.get(Job, job_id)
        assert job is not None
        job.cancel_requested = ending == "cancelled"
        await session.commit()
    recorded: list[str] = []

    async def record_failure(*_: Any, reason: str, **__: Any) -> None:
        recorded.append(reason)

    monkeypatch.setattr(handler.evaluation, "record_failure", record_failure)

    async def child(function: str, payload: dict) -> None:
        if ending == "cancelled":
            raise JobCancelledError("Canceled")
        raise asyncio.CancelledError

    context = replace(
        _context(job_id, {"movie_id": movie_id, "evaluation_id": 5}, child), timeout_s=0.2
    )
    if signal:
        context.cancel.set()
    with pytest.raises((JobCancelledError, asyncio.CancelledError)):
        await handler.masked_run(context)
    assert recorded == [reason]


async def test_a_normal_run_hands_the_child_no_mask(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    await _taste(sessions, movie_id)
    calls: list[dict] = []
    job_id = await _job(sessions, 41)
    await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child(calls)))
    (payload,) = calls
    assert "mask" not in payload
    assert payload["profile"]["sha256"] == PROFILE_SHA
    # Read from the connections table for this run, and handed to the child only.
    assert payload["tmdb_token"] == "tmdb-token-for-runs"
    async with sessions() as session:
        job = await session.get(Job, job_id)
        assert job is not None and "tmdb-token-for-runs" not in json.dumps(job.payload)
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
        assert run is not None and not run.masked


async def test_a_run_reads_the_token_saved_after_the_import(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token changed on the Settings page reaches the next run; the environment's is no
    longer read once the row exists."""
    from marquee.db.models import Connection
    from marquee.fs.secrets import SecretCipher

    movie_id = await _movie(sessions)
    calls: list[dict] = []
    first = await _job(sessions, 43)
    await handler.poster_run(_context(first, {"movie_id": movie_id}, _fake_child(calls)))
    async with sessions() as session:
        row = (await session.scalars(select(Connection))).one()
        row.secret = SecretCipher.from_key_file().encrypt("a-newer-token")
        await session.commit()
    second = await _job(sessions, 44)
    await handler.poster_run(_context(second, {"movie_id": movie_id}, _fake_child(calls)))
    assert [payload["tmdb_token"] for payload in calls] == ["tmdb-token-for-runs", "a-newer-token"]


async def test_a_run_without_a_tmdb_token_fails_before_it_starts(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "TMDB_READ_ACCESS_TOKEN", None)
    movie_id = await _movie(sessions)
    job_id = await _job(sessions, 45)
    with pytest.raises(PermanentJobError, match="TMDB is not set"):
        await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child([])))
    async with sessions() as session:
        assert await runs.run_for_job(session, job_id) is None


async def test_a_movie_without_an_active_positive_cannot_be_masked(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    job_id = await _masked_job(sessions, 42)
    with pytest.raises(
        PermanentJobError, match="has no liked training poster, so a blind run is not possible"
    ):
        await handler.masked_run(_context(job_id, {"movie_id": movie_id}, _fake_child([])))
    async with sessions() as session:
        assert await runs.run_for_job(session, job_id) is None


async def test_a_masked_run_drops_its_stage_folders(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    await _taste(sessions, movie_id)
    job_id = await _masked_job(sessions, 46)

    result = await handler.masked_run(
        _context(job_id, {"movie_id": movie_id}, _fake_child([], stages=True))
    )

    assert result["masked"] is True and result["large"] is None
    assert _listing(result["run_folder"]) == sorted(KEPT)


async def test_a_movie_keeps_only_its_newest_masked_run(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    await _taste(sessions, movie_id)
    normal_job = await _job(sessions, 43)
    await handler.poster_run(_context(normal_job, {"movie_id": movie_id}, _fake_child([])))
    first = await handler.masked_run(
        _context(await _masked_job(sessions, 44), {"movie_id": movie_id}, _fake_child([]))
    )
    assert first["removed_masked_runs"] == []
    second = await handler.masked_run(
        _context(await _masked_job(sessions, 45), {"movie_id": movie_id}, _fake_child([]))
    )
    assert second["removed_masked_runs"] == [first["run_id"]]
    assert not (settings.runs_dir / first["run_folder"]).exists()
    assert (settings.runs_dir / second["run_folder"]).is_dir()
    async with sessions() as session:
        kept = list(
            await session.scalars(
                select(PosterRun.id).where(PosterRun.movie_id == movie_id).order_by(PosterRun.id)
            )
        )
        normal = await runs.run_for_job(session, normal_job)
        assert normal is not None
        assert kept == [normal.id, second["run_id"]]
        assert (
            await session.scalar(
                select(func.count())
                .select_from(RunCandidate)
                .where(RunCandidate.run_id == first["run_id"])
            )
            == 0
        )
    assert (settings.runs_dir / normal.run_folder).is_dir()


async def test_a_masked_run_and_a_normal_run_of_one_movie_queue_side_by_side(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    from marquee.jobs import queue

    movie_id = await _movie(sessions)
    async with sessions() as session:
        normal, created_normal = await handler.enqueue_run(session, movie_id)
        masked, created_masked = await queue.enqueue(
            session, handler.POSTER_RUN_MASKED, {"movie_id": movie_id}
        )
        again, created_again = await queue.enqueue(
            session, handler.POSTER_RUN_MASKED, {"movie_id": movie_id}
        )
    assert created_normal and created_masked and not created_again
    assert normal.id != masked.id and again.id == masked.id


# ── Unranked runs ─────────────────────────────────────────────────────────


async def _set_run_type(sessions: async_sessionmaker[AsyncSession], value: str) -> None:
    async with sessions() as session:
        await app_settings.save(session, {"run_type": value})


def _unranked_child(calls: list[dict], write: Callable[..., None]) -> Any:
    async def gpu(function: str, payload: dict) -> dict:
        assert function == handler.UNRANKED_CHILD_FUNCTION
        calls.append(payload)
        write(settings.runs_dir / payload["run_folder"])
        return {
            "status": "completed",
            "counts": {"posters_found": 5, "posters": 3, "designs": 2},
            "stages": [{"stage": "fetch", "survivors": 4, "seconds": 0.1}],
            "scorer": None,
            "engine_run_id": "f" * 32,
            "ai_model": None,
            "profile_sha256": None,
            "pick_file": None,
        }

    return gpu


async def test_the_run_type_is_read_when_the_run_starts(
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    unranked_folder: Callable[..., None],
    large_copies: list[tuple[str, list[str]]],
) -> None:
    movie_id = await _movie(sessions)
    await _taste(sessions, movie_id)
    monkeypatch.setattr(settings, "DEPLOY_POLICY", "all")
    job_id = await _job(sessions, 60)  # queued before the switch
    await _set_run_type(sessions, "unranked")
    calls: list[dict] = []

    result = await handler.poster_run(
        _context(job_id, {"movie_id": movie_id}, _unranked_child(calls, unranked_folder))
    )

    (payload,) = calls
    assert (payload["profile"], payload["residual"]) == (None, None)
    assert payload["engine"] == engine_settings.payload_of({})
    assert result["run_type"] == "unranked"
    assert (result["posters"], result["designs"], result["ranked_total"]) == (3, 2, 0)
    assert result["pick"] is None and result["deploy"] is None and result["large"] is None
    assert large_copies == []
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
        assert run is not None and run.state == "completed" and run.run_type == "unranked"
        assert run.text_policy is None and run.ranked_count is None
        writes = await session.scalar(
            select(func.count()).select_from(Job).where(Job.kind == "poster_deploy")
        )
    assert writes == 0  # no pick, so the policy "All" deploys nothing
    assert _listing(run.run_folder) == [
        "fanart-7.jpg",
        "one-a.jpg",
        "one-b.jpg",
        "run.json",
        "twin.jpg",
    ]

    # The same job again, after a worker restart: the recorded run is reported, not made again.
    again = await handler.poster_run(
        _context(job_id, {"movie_id": movie_id}, _unranked_child(calls, unranked_folder))
    )
    assert len(calls) == 1
    assert again["already_completed"] is True
    assert (again["run_type"], again["posters"], again["designs"]) == ("unranked", 3, 2)


async def test_switching_back_gives_a_ranked_run_again(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    await _set_run_type(sessions, "unranked")
    job_id = await _job(sessions, 61)
    await _set_run_type(sessions, "ranked")
    result = await handler.poster_run(_context(job_id, {"movie_id": movie_id}, _fake_child([])))
    assert "run_type" not in result and result["ranked_total"] == 1


async def test_a_masked_run_is_ranked_whatever_the_setting_says(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    movie_id = await _movie(sessions)
    await _taste(sessions, movie_id)
    await _set_run_type(sessions, "unranked")
    job_id = await _masked_job(sessions, 62)
    calls: list[dict] = []
    await handler.masked_run(_context(job_id, {"movie_id": movie_id}, _fake_child(calls)))
    assert calls[0]["profile"] is not None
    async with sessions() as session:
        run = await runs.run_for_job(session, job_id)
    assert run is not None and run.masked and run.run_type == "ranked"


@pytest.mark.taste_profile_gate
async def test_unranked_runs_are_queued_without_a_taste_profile_and_evaluations_are_not(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from marquee.config import pipeline_settings

    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", tmp_path / "none.npz")
    movie_id = await _movie(sessions)
    async with sessions() as session:
        for number, kind in ((70, "poster_run"), (71, "poster_run_masked")):
            session.add(
                Job(
                    id=number,
                    kind=kind,
                    job_class="gpu",
                    state="failed",
                    payload={"movie_id": movie_id},
                )
            )
        await session.commit()
        with pytest.raises(handler.NoTasteProfileError):
            await handler.enqueue_run(session, movie_id)
        with pytest.raises(handler.NoTasteProfileError):
            await handler.check_retry(session, 70)

        await app_settings.save(session, {"run_type": "unranked"})
        await handler.check_retry(session, 70)
        with pytest.raises(handler.NoTasteProfileError):
            await handler.check_retry(session, 71)
        with pytest.raises(handler.NoTasteProfileError):
            await handler.enqueue_evaluation(session)
        _, created = await handler.enqueue_run(session, movie_id)
        assert created
        _, children, found = await handler.enqueue_scope(session, "all", limit=None)
        assert found == 1 and children == []  # its run is queued already
