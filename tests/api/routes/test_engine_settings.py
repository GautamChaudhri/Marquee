"""The Engine tab's routes: the values and their defaults, a save all or nothing, whether
the newest blind evaluation measured them, and the estimate for other weights."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.artwork import runs
from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import AppSetting, Evaluation, EvaluationResult, Job, Movie, PosterRun
from marquee.library import engine_settings
from marquee.taste import estimate

pytestmark = pytest.mark.db

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
DEFAULT_WEIGHTS = engine_settings.defaults()["engine_weights"]


@pytest.fixture(autouse=True)
def _signed_in(client: AsyncClient, api_key: str) -> None:
    client.headers["X-Api-Key"] = api_key


@pytest.fixture(autouse=True)
def _no_cached_evaluation() -> None:
    # Every test database counts evaluations from 1; the API process keeps one by id.
    estimate._cache.clear()


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setattr(settings, "DATA_DIR", folder)
    return folder


async def _stored(db_engine: AsyncEngine) -> dict[str, object]:
    async with create_session_factory(db_engine)() as session:
        return {row.key: row.value for row in await session.scalars(select(AppSetting))}


async def _evaluation(
    db_engine: AsyncEngine,
    engine: dict[str, Any] | None,
    *,
    ranked: list[tuple[str, str, list[dict]]] = (),  # type: ignore[assignment]
) -> int:
    """A succeeded evaluation; ``ranked`` is ``(folder, owner's file, archive rows)`` per
    hand pick it ranked, each with a run whose archive is written."""
    async with create_session_factory(db_engine)() as session:
        job = Job(kind="batch", job_class="batch", state="succeeded")
        session.add(job)
        await session.flush()
        row = Evaluation(
            job_id=job.id,
            profile_sha256="a" * 64,
            scorer="weighted",
            movies=len(ranked) + 1,
            queued=len(ranked) + 1,
            engine=engine,
        )
        session.add(row)
        await session.flush()
        for index, (folder, owner, rows) in enumerate(ranked):
            movie = Movie(
                radarr_id=100 + index,
                title=f"Movie {index}",
                sort_title=f"movie {index}",
                radarr_path=f"/radarr/Movie {index}",
                has_file=True,
                tmdb_id=1000 + index,
                last_seen_at=NOW,
            )
            session.add(movie)
            await session.flush()
            run = PosterRun(
                movie_id=movie.id, state="completed", run_folder=folder, started_at=NOW, masked=True
            )
            session.add(run)
            await session.flush()
            (settings.runs_dir / folder).mkdir(parents=True)
            (settings.runs_dir / folder / runs.RUN_ARCHIVE).write_text(
                json.dumps({"diagnostic_ledger": {"version": 1, "candidates": rows}})
            )
            session.add(
                EvaluationResult(
                    evaluation_id=row.id,
                    movie_id=movie.id,
                    exemplar_source="seed",
                    run_id=run.id,
                    outcome="ranked",
                    match_file=owner,
                    rank=1,
                    ranked_count=len(rows),
                    card=1,
                    cards=len(rows),
                    same_design=True,
                    pick_is_match=True,
                )
            )
        gated_movie = Movie(
            radarr_id=900 + row.id,
            title=f"Gated {row.id}",
            sort_title=f"gated {row.id}",
            radarr_path=f"/radarr/Gated {row.id}",
            has_file=True,
            tmdb_id=900 + row.id,
            last_seen_at=NOW,
        )
        session.add(gated_movie)
        await session.flush()
        session.add(
            EvaluationResult(
                evaluation_id=row.id,
                movie_id=gated_movie.id,
                exemplar_source="seed",
                outcome="gated",
                match_file="gated.jpg",
                stage="ocr",
                reason="text_heavy",
            )
        )
        await session.commit()
        return row.id


def _row(file: str, rank: int, stack: int, **features: float) -> dict:
    return {"orig_filename": file, "rank": rank, "stack_id": stack, "normalized_features": features}


async def test_get_answers_the_values_their_defaults_and_nothing_measured(
    client: AsyncClient,
) -> None:
    response = await client.get("/api/settings/engine")
    assert response.status_code == 200
    body = response.json()
    assert body["values"] == body["defaults"]  # no environment value in the tests
    assert body["defaults"]["weights"] == DEFAULT_WEIGHTS
    assert body["defaults"]["text_mode"] == "title_only"
    assert body["text_modes"] == list(engine_settings.OFFERED_TEXT_MODES)
    assert body["measured"] is False and body["evaluation"] is None
    assert body["learned_correction"] == {"answered": 0, "needed": 25, "in_use": False}


async def test_put_saves_a_subset_and_answers_as_get(
    client: AsyncClient, db_engine: AsyncEngine
) -> None:
    response = await client.put(
        "/api/settings/engine",
        json={
            "text_mode": "custom",
            "text_allowed": ["studio"],
            "weights": {**DEFAULT_WEIGHTS, "face_area": 0.3, "provenance": 0},
            "min_width": 1000,
            "group_similarity": 0.9,
            "title_piece_rule": True,
        },
    )
    assert response.status_code == 200
    values = response.json()["values"]
    assert values["text_mode"] == "custom" and values["text_allowed"] == ["studio"]
    assert values["weights"]["face_area"] == 0.3 and values["weights"]["provenance"] == 0
    assert (values["min_width"], values["group_similarity"]) == (1000, 0.9)
    assert values["title_piece_rule"] is True
    assert values["min_aesthetic"] == 4.5
    assert set(await _stored(db_engine)) == {
        "engine_text_mode",
        "engine_text_allowed",
        "engine_weights",
        "engine_min_width",
        "engine_group_similarity",
        "engine_title_piece_rule",
    }
    assert (await client.get("/api/settings/engine")).json() == response.json()


@pytest.mark.parametrize(
    "body",
    [
        {"min_width": 499},
        {"min_width": 1000.0},
        {"min_aesthetic": "5"},
        {"min_aesthetic_rescued": 4.6},
        {"group_similarity": 0.96},
        {"learned_correction": "residual"},
        {"text_mode": "season"},
        {"text_allowed": ["title"]},
        {"weights": {**DEFAULT_WEIGHTS, "knn_sim": 0.41}},
        {"weights": {**DEFAULT_WEIGHTS, "knn_sim": "0.2"}},
        {"weights": dict.fromkeys(DEFAULT_WEIGHTS, 0)},
        {"weights": {"knn_sim": 0.2}},
        {"weights": {**DEFAULT_WEIGHTS, "resolution": 0.1}},
        {"preferred_lang": "en"},
        {"min_width": 1000, "small_copy_retry": "no"},
    ],
)
async def test_a_bad_value_refuses_the_whole_save(
    client: AsyncClient, db_engine: AsyncEngine, body: dict
) -> None:
    response = await client.put("/api/settings/engine", json=body)
    assert response.status_code == 422
    assert await _stored(db_engine) == {}


async def test_the_joined_aesthetic_bound_is_checked_on_the_result(
    client: AsyncClient,
) -> None:
    raised = await client.put("/api/settings/engine", json={"min_aesthetic": 6})
    assert raised.status_code == 200
    rescued = await client.put("/api/settings/engine", json={"min_aesthetic_rescued": 5.5})
    assert rescued.status_code == 200
    lowered = await client.put("/api/settings/engine", json={"min_aesthetic": 5})
    assert lowered.status_code == 422 and "not above" in lowered.json()["detail"]


async def test_phase_two_routes_take_no_engine_value(client: AsyncClient) -> None:
    response = await client.put("/api/settings", json={"engine_min_width": 1000})
    assert response.status_code == 422
    assert "engine_min_width" not in (await client.get("/api/settings")).json()["values"]


async def test_measured_follows_values_not_times(
    client: AsyncClient, db_engine: AsyncEngine, data: Path
) -> None:
    # An evaluation from before the column ran with the code's defaults: measured.
    await _evaluation(db_engine, None)
    body = (await client.get("/api/settings/engine")).json()
    assert body["measured"] is True
    assert body["evaluation"]["figures"] == {
        "top_pick": 0,
        "first_three": 0,
        "first_five": 0,
        "total": 1,
    }
    changed = await client.put("/api/settings/engine", json={"min_width": 1000})
    assert changed.json()["measured"] is False
    reverted = await client.put("/api/settings/engine", json={"min_width": 500})
    assert reverted.json()["measured"] is True
    # A newer evaluation that recorded other values is the one compared.
    async with create_session_factory(db_engine)() as session:
        recorded = await engine_settings.payload(session)
    recorded["fields"]["GATE_MIN_WIDTH"] = 2000
    await _evaluation(db_engine, recorded)
    assert (await client.get("/api/settings/engine")).json()["measured"] is False
    again = await client.put("/api/settings/engine", json={"min_width": 2000})
    assert again.json()["measured"] is True


async def test_the_estimate_needs_an_evaluation(client: AsyncClient, data: Path) -> None:
    response = await client.post("/api/settings/engine/estimate", json={"weights": DEFAULT_WEIGHTS})
    assert response.status_code == 409 and "No blind evaluation" in response.json()["detail"]


async def test_the_estimate_needs_a_ranked_hand_pick_still_kept(
    client: AsyncClient, db_engine: AsyncEngine, data: Path
) -> None:
    await _evaluation(db_engine, None)
    response = await client.post("/api/settings/engine/estimate", json={"weights": DEFAULT_WEIGHTS})
    assert response.status_code == 409 and "no ranked hand pick" in response.json()["detail"]


async def test_the_estimate_scores_the_evaluation_again(
    client: AsyncClient, db_engine: AsyncEngine, data: Path
) -> None:
    # Two designs: the owner's ("own.jpg") wins on taste match, the other on faces.
    rows = [
        _row("own.jpg", 1, 0, knn_sim=0.9, face_area=0.1),
        _row("other.jpg", 2, 1, knn_sim=0.2, face_area=0.6),
    ]
    await _evaluation(db_engine, None, ranked=[("00000001-movie", "own.jpg", rows)])
    asked = {**dict.fromkeys(DEFAULT_WEIGHTS, 0.0), "face_area": 0.4, "knn_sim": 0.01}
    response = await client.post("/api/settings/engine/estimate", json={"weights": asked})
    assert response.status_code == 200
    body = response.json()
    assert body["defaults"] == {"top_pick": 1, "first_three": 1, "first_five": 1, "total": 2}
    assert body["weights"] == {"top_pick": 0, "first_three": 1, "first_five": 1, "total": 2}
    assert body["missing"] == 0
    stored = await _stored(db_engine)
    assert stored == {}  # nothing written


async def test_the_estimate_refuses_bad_weights(client: AsyncClient) -> None:
    response = await client.post(
        "/api/settings/engine/estimate", json={"weights": {**DEFAULT_WEIGHTS, "knn_sim": 0.5}}
    )
    assert response.status_code == 422


async def test_textless_is_refused(client: AsyncClient, db_engine: AsyncEngine) -> None:
    response = await client.put("/api/settings/engine", json={"text_mode": "textless"})
    assert response.status_code == 422
    assert await _stored(db_engine) == {}


@pytest.mark.parametrize("category", ["tagline", "director", "rating", "billing"])
async def test_categories_not_proven_are_refused(
    client: AsyncClient, db_engine: AsyncEngine, category: str
) -> None:
    response = await client.put(
        "/api/settings/engine", json={"text_mode": "custom", "text_allowed": [category]}
    )
    assert response.status_code == 422
    assert await _stored(db_engine) == {}
