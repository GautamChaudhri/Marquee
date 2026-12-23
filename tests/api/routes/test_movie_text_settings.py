"""A movie's own text settings, the re-sort, and applying a new active profile to the runs
awaiting review: every answer of the five routes. Each run is a whole run made through the
engine with a stand-in reader and feature extractor (``fake_run`` in tests/conftest.py), so a
re-sort works from a real record. Against a real PostgreSQL server."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from marquee.artwork import runs
from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import Job, Movie, PosterRun, PreferenceEvent, RunCandidate
from marquee.jobs.handlers.poster_run import enqueue_run
from marquee.library import text_profiles
from marquee.pipeline import resort as engine
from marquee.pipeline.text_profiles import BUILTINS

pytestmark = pytest.mark.db

NOW = datetime(2026, 12, 19, tzinfo=UTC)
TITLE_ONLY_POLICY = text_profiles.policy_payload(text_profiles.TextPolicy(BUILTINS["title_only"]))
DATE = "In theaters December"


@pytest.fixture
def signed_in(client: AsyncClient, api_key: str) -> AsyncClient:
    client.headers["X-Api-Key"] = api_key
    return client


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    settings.runs_dir.mkdir(parents=True)
    return settings.runs_dir


async def _movie_with_run(
    db_engine: AsyncEngine,
    fake_run,
    radarr_id: int,
    *,
    recorded: bool = True,
) -> dict[str, int]:
    """A movie and its completed run awaiting review, made under Title only."""
    async with create_session_factory(db_engine)() as session:
        movie = Movie(
            radarr_id=radarr_id,
            title=f"Dune {radarr_id}",
            sort_title=f"dune {radarr_id}",
            radarr_path=f"/radarr/Dune {radarr_id}",
            has_file=True,
            is_present=True,
            tmdb_id=1000 + radarr_id,
            tmdb_enriched_at=NOW,
            last_seen_at=NOW,
        )
        session.add(movie)
        await session.flush()
        folder_name = f"{radarr_id:08d}-dune"
        fake_run(settings.runs_dir / folder_name, BUILTINS["title_only"])
        if not recorded:
            (settings.runs_dir / folder_name / engine.RESORT_RECORD).unlink()
        read = runs.read_run_folder(settings.runs_dir / folder_name)
        run = PosterRun(
            movie_id=movie.id,
            state="completed",
            run_folder=folder_name,
            started_at=NOW,
            finished_at=NOW,
            counts={"ranked": read.ranked_total},
            engine_status="completed",
            scorer_name="weighted",
            ranked_count=read.ranked_total,
            text_policy=TITLE_ONLY_POLICY if recorded else None,
        )
        session.add(run)
        await session.flush()
        pick = read.ranked[0]["file"] if read.ranked else None
        session.add_all(
            RunCandidate(
                run_id=run.id,
                source_file=c.source_file,
                sha256=c.sha256,
                stage_reached=c.stage_reached,
                gate_decision=c.gate_decision,
                rejection_reason=c.rejection_reason,
                rank=c.rank,
                final_score=c.final_score,
                stack_rank=c.stack_rank,
                stack_label=c.stack_label,
                is_pick=c.source_file == pick,
            )
            for c in read.candidates
        )
        await session.commit()
        return {"movie": movie.id, "run": run.id}


async def _id_of(db_engine: AsyncEngine, key: str) -> int:
    from marquee.db.models import TextProfileRow

    async with create_session_factory(db_engine)() as session:
        return await session.scalar(select(TextProfileRow.id).where(TextProfileRow.key == key))


async def _rows(db_engine: AsyncEngine, run_id: int) -> dict[str, RunCandidate]:
    async with create_session_factory(db_engine)() as session:
        rows = await session.scalars(select(RunCandidate).where(RunCandidate.run_id == run_id))
        return {row.source_file: row for row in rows}


async def _jobs(db_engine: AsyncEngine) -> list[str]:
    async with create_session_factory(db_engine)() as session:
        return list(await session.scalars(select(Job.kind).order_by(Job.id)))


async def test_get_answers_the_settings_the_policy_and_the_run(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path
) -> None:
    ids = await _movie_with_run(db_engine, fake_run, 1)
    answer = await signed_in.get(f"/api/movies/{ids['movie']}/text-settings")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["profile_id"], body["extra_allowed"]) == (None, [])
    assert body["effective"]["key"] == body["active"]["key"] == "title_only"
    assert body["run"] == {
        "state": "current",
        "run_id": ids["run"],
        "sorted_with": "Title only",
        "reason": None,
    }
    assert (await signed_in.get("/api/movies/999/text-settings")).status_code == 404


async def test_saving_an_override_resorts_the_run_at_once(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path
) -> None:
    ids = await _movie_with_run(db_engine, fake_run, 1)
    before = await _rows(db_engine, ids["run"])
    textless = await _id_of(db_engine, "textless")
    answer = await signed_in.put(
        f"/api/movies/{ids['movie']}/text-settings",
        json={"profile_id": textless, "extra_allowed": []},
    )
    assert answer.status_code == 200
    body = answer.json()
    assert (body["result"], body["ranked_before"], body["ranked_after"]) == ("resorted", 2, 1)
    assert body["profile_id"] == textless and body["effective"]["key"] == "textless"
    assert body["run"]["state"] == "current" and body["run"]["sorted_with"] == "Textless"
    after = await _rows(db_engine, ids["run"])
    # The same rows, updated in place.
    assert {name: row.id for name, row in after.items()} == {
        name: row.id for name, row in before.items()
    }
    assert after["d_textless.png"].rank == 1 and after["d_textless.png"].is_pick
    assert after["a_title.png"].rank is None
    assert after["a_title.png"].rejection_reason == "has_title"
    archive = json.loads((data / "00000001-dune" / runs.RUN_ARCHIVE).read_text())
    assert archive["recommendation"]["orig_filename"] == "d_textless.png"
    async with create_session_factory(db_engine)() as session:
        run = await session.get(PosterRun, ids["run"])
        assert run.text_policy["profile"]["key"] == "textless"
        assert run.resorted_at is not None and run.ranked_count == 1
    # Only the large copy of the newly ranked poster is queued: no deploy, no run.
    assert await _jobs(db_engine) == ["poster_large"]
    assert body["large_job_id"] is not None
    # The run page names the policy the run is sorted with.
    detail = (await signed_in.get(f"/api/runs/{ids['run']}")).json()
    assert detail["text_profile"] == "Textless" and detail["policy_changed"] is False


async def test_saving_the_same_again_does_nothing_and_a_repeat_resort_is_the_same(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path
) -> None:
    ids = await _movie_with_run(db_engine, fake_run, 1)
    body = {"profile_id": None, "extra_allowed": [DATE]}
    first = (await signed_in.put(f"/api/movies/{ids['movie']}/text-settings", json=body)).json()
    assert first["result"] == "resorted" and first["ranked_after"] == 3
    rows = {n: (r.rank, r.final_score) for n, r in (await _rows(db_engine, ids["run"])).items()}
    again = (await signed_in.put(f"/api/movies/{ids['movie']}/text-settings", json=body)).json()
    assert again["result"] == "nothing"
    resorted = await signed_in.post(f"/api/runs/{ids['run']}/resort")
    assert resorted.status_code == 200 and resorted.json()["ranked_after"] == 3
    assert {
        n: (r.rank, r.final_score) for n, r in (await _rows(db_engine, ids["run"])).items()
    } == rows
    detail = (await signed_in.get(f"/api/runs/{ids['run']}")).json()
    assert detail["extra_allowed"] == [DATE]


@pytest.mark.parametrize(
    "body",
    [
        {"profile_id": None, "extra_allowed": [f"phrase {n}" for n in range(11)]},
        {"profile_id": None, "extra_allowed": ["x" * 81]},
        {"profile_id": None, "extra_allowed": ["Coming soon", "COMING SOON"]},
        {"profile_id": None, "extra_allowed": ["  "]},
        {"profile_id": 999, "extra_allowed": []},
        {"profile_id": None},
        {"profile_id": None, "extra_allowed": [], "extra": 1},
    ],
)
async def test_a_bad_save_is_422_and_saves_nothing(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path, body: dict
) -> None:
    ids = await _movie_with_run(db_engine, fake_run, 1)
    answer = await signed_in.put(f"/api/movies/{ids['movie']}/text-settings", json=body)
    assert answer.status_code == 422
    assert "phrase 1" not in answer.text and "xxxx" not in answer.text
    got = (await signed_in.get(f"/api/movies/{ids['movie']}/text-settings")).json()
    assert (got["profile_id"], got["extra_allowed"]) == (None, [])


async def test_a_run_made_before_resorts_needs_a_rerun_and_the_save_still_stands(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path
) -> None:
    ids = await _movie_with_run(db_engine, fake_run, 1, recorded=False)
    textless = await _id_of(db_engine, "textless")
    body = (
        await signed_in.put(
            f"/api/movies/{ids['movie']}/text-settings",
            json={"profile_id": textless, "extra_allowed": []},
        )
    ).json()
    assert body["result"] == "rerun_required" and body["profile_id"] == textless
    assert body["run"]["state"] == "rerun_required"
    assert body["run"]["reason"] == "The run was made by an earlier version"
    assert await _jobs(db_engine) == []
    refused = await signed_in.post(f"/api/runs/{ids['run']}/resort")
    assert refused.status_code == 409
    assert refused.json()["detail"] == "The run was made by an earlier version. Rerun required."


async def test_a_run_of_the_movie_queued_means_a_rerun(
    signed_in: AsyncClient, db_engine: AsyncEngine, db_session: AsyncSession, fake_run, data
) -> None:
    ids = await _movie_with_run(db_engine, fake_run, 1)
    await enqueue_run(db_session, ids["movie"])
    await db_session.commit()
    textless = await _id_of(db_engine, "textless")
    body = (
        await signed_in.put(
            f"/api/movies/{ids['movie']}/text-settings",
            json={"profile_id": textless, "extra_allowed": []},
        )
    ).json()
    assert body["result"] == "rerun_required"
    assert body["run"]["reason"] == "A run of this movie is queued or running"
    refused = await signed_in.post(f"/api/runs/{ids['run']}/resort")
    assert refused.status_code == 409


async def test_an_answered_run_is_never_resorted(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path
) -> None:
    ids = await _movie_with_run(db_engine, fake_run, 1)
    async with create_session_factory(db_engine)() as session:
        pick = await session.scalar(
            select(RunCandidate).where(RunCandidate.run_id == ids["run"], RunCandidate.is_pick)
        )
        session.add(
            PreferenceEvent(
                subject_kind="movie",
                movie_id=ids["movie"],
                run_id=ids["run"],
                action="approval",
                chosen_source_file=pick.source_file,
                exposed=[],
                context={},
                idempotency_key="k",
            )
        )
        await session.commit()
    assert (await signed_in.post(f"/api/runs/{ids['run']}/resort")).status_code == 409
    assert (await signed_in.post("/api/runs/999/resort")).status_code == 404
    textless = await _id_of(db_engine, "textless")
    body = (
        await signed_in.put(
            f"/api/movies/{ids['movie']}/text-settings",
            json={"profile_id": textless, "extra_allowed": []},
        )
    ).json()
    assert body["result"] == "nothing" and body["run"]["state"] == "none"


async def test_the_movie_list_marks_and_filters_movies_with_their_own_settings(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path
) -> None:
    first = await _movie_with_run(db_engine, fake_run, 1)
    await _movie_with_run(db_engine, fake_run, 2)
    await signed_in.put(
        f"/api/movies/{first['movie']}/text-settings",
        json={"profile_id": None, "extra_allowed": [DATE]},
    )
    items = (await signed_in.get("/api/movies")).json()["items"]
    assert {i["id"]: i["has_text_settings"] for i in items} == {
        first["movie"]: True,
        first["movie"] + 1: False,
    }
    custom = (await signed_in.get("/api/movies", params={"text_settings": "custom"})).json()
    assert [i["id"] for i in custom["items"]] == [first["movie"]]
    # Back to nothing of its own: the row goes.
    await signed_in.put(
        f"/api/movies/{first['movie']}/text-settings",
        json={"profile_id": None, "extra_allowed": []},
    )
    assert (await signed_in.get("/api/movies", params={"text_settings": "custom"})).json()[
        "total"
    ] == 0


async def test_profiles_count_their_overrides_and_a_deleted_one_returns_movies_to_active(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path
) -> None:
    ids = await _movie_with_run(db_engine, fake_run, 1)
    made = (
        await signed_in.post(
            "/api/text-profiles", json={"name": "Mine", "rules": {"title": "required"}}
        )
    ).json()
    await signed_in.put(
        f"/api/movies/{ids['movie']}/text-settings",
        json={"profile_id": made["id"], "extra_allowed": []},
    )
    listed = (await signed_in.get("/api/text-profiles")).json()["profiles"]
    assert {p["key"]: p["movies"] for p in listed}[made["key"]] == 1
    assert (await signed_in.delete(f"/api/text-profiles/{made['id']}")).status_code == 204
    got = (await signed_in.get(f"/api/movies/{ids['movie']}/text-settings")).json()
    assert got["profile_id"] is None and got["effective"]["key"] == "title_only"
    assert (await signed_in.get("/api/movies", params={"text_settings": "custom"})).json()[
        "total"
    ] == 0


async def test_a_new_active_profile_counts_and_applies_to_movies_that_follow_it(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path
) -> None:
    follows = await _movie_with_run(db_engine, fake_run, 1)
    old_run = await _movie_with_run(db_engine, fake_run, 2, recorded=False)
    overrides = await _movie_with_run(db_engine, fake_run, 3)
    title_only = await _id_of(db_engine, "title_only")
    await signed_in.put(
        f"/api/movies/{overrides['movie']}/text-settings",
        json={"profile_id": title_only, "extra_allowed": []},
    )
    # A run made before re-sorts is never known to be sorted with the active profile.
    before = (await signed_in.get("/api/review/text-profile")).json()
    assert before == {"active": {"id": title_only, "name": "Title only"}, "count": 1}

    textless = await _id_of(db_engine, "textless")
    await signed_in.post(f"/api/text-profiles/{textless}/activate")
    asked = (await signed_in.get("/api/review/text-profile")).json()
    assert asked == {"active": {"id": textless, "name": "Textless"}, "count": 2}

    applied = (await signed_in.post("/api/review/text-profile/apply")).json()
    assert (applied["resorted"], applied["queued"]) == (1, 1)
    assert applied["batch_job_id"] is not None
    assert (await _rows(db_engine, follows["run"]))["d_textless.png"].rank == 1
    # The movie with an override keeps its profile and its run.
    assert (await _rows(db_engine, overrides["run"]))["a_title.png"].rank is not None
    # The movie queued to run again leaves the movies awaiting review until it is done.
    assert (await signed_in.get("/api/review/text-profile")).json()["count"] == 0
    kinds = await _jobs(db_engine)
    assert "poster_deploy" not in kinds and kinds.count("poster_run") == 1
    del old_run


async def test_applying_goes_on_past_a_run_that_cannot_be_resorted(
    signed_in: AsyncClient, db_engine: AsyncEngine, fake_run, data: Path
) -> None:
    """A refused re-sort rolls the session back; the movies after it in the list are still
    re-sorted or queued (the owner's library, 2026-12-20: 23 older runs listed before and
    between three newer ones, and the request failed)."""
    first_old = await _movie_with_run(db_engine, fake_run, 1, recorded=False)
    follows = await _movie_with_run(db_engine, fake_run, 2)
    second_old = await _movie_with_run(db_engine, fake_run, 3, recorded=False)
    also_follows = await _movie_with_run(db_engine, fake_run, 4)
    textless = await _id_of(db_engine, "textless")
    await signed_in.post(f"/api/text-profiles/{textless}/activate")
    assert (await signed_in.get("/api/review/text-profile")).json()["count"] == 4

    answer = await signed_in.post("/api/review/text-profile/apply")
    assert answer.status_code == 200
    applied = answer.json()
    assert (applied["resorted"], applied["queued"]) == (2, 2)
    for ids in (follows, also_follows):
        assert (await _rows(db_engine, ids["run"]))["d_textless.png"].rank == 1
    assert (await _jobs(db_engine)).count("poster_run") == 2
    assert (await signed_in.get("/api/review/text-profile")).json()["count"] == 0
    del first_old, second_old


async def test_applying_a_profile_leaves_unranked_runs_alone(
    signed_in: AsyncClient,
    db_engine: AsyncEngine,
    fake_run,
    data: Path,
    unranked_run: Callable[..., Any],
) -> None:
    follows = await _movie_with_run(db_engine, fake_run, 1)
    other = await _movie_with_run(db_engine, fake_run, 2)
    async with create_session_factory(db_engine)() as session:
        unranked = await unranked_run(session, other["movie"])
    textless = await _id_of(db_engine, "textless")
    await signed_in.post(f"/api/text-profiles/{textless}/activate")
    assert (await signed_in.get("/api/review/text-profile")).json()["count"] == 1
    applied = (await signed_in.post("/api/review/text-profile/apply")).json()
    assert (applied["resorted"], applied["queued"]) == (1, 0)
    assert (await _rows(db_engine, unranked["run"]))["one-a.jpg"].rank is None
    del follows
    text = (await signed_in.get(f"/api/movies/{other['movie']}/text-settings")).json()
    assert text["run"]["state"] == "none"
