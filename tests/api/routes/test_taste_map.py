"""The taste map's two routes against the test database, with map files written directly
(the build has its own tests)."""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import pipeline_settings, settings
from marquee.db.models import Exemplar, Job, Movie, PreferenceEvent
from marquee.db.models.evaluation import Evaluation, EvaluationResult
from marquee.taste import map_file, map_view, rebuild

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
MODEL = pipeline_settings.AI_MODEL


@pytest.fixture
def headers(api_key: str) -> dict[str, str]:
    return {"X-Api-Key": api_key}


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    map_view._cache.clear()
    return tmp_path / "data"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


async def _movie(
    session: AsyncSession, n: int, title: str, genres: list[str], year: int | None = 2001
) -> Movie:
    movie = Movie(
        radarr_id=n,
        title=title,
        sort_title=title.lower(),
        year=year,
        genres=genres,
        radarr_path=f"/radarr/movies/{title}",
        has_file=True,
        last_seen_at=NOW,
    )
    session.add(movie)
    await session.flush()
    return movie


async def _liked(session: AsyncSession, movie: Movie, key: str, state: str = "active") -> Exemplar:
    row = Exemplar(
        movie_id=movie.id,
        polarity="positive",
        weight=1.0,
        source="seed",
        state=state,
        sha256=_sha(key),
        file_name=f"{_sha(key)}.png",
        staged_name=f"{movie.title} ({movie.year}).png",
        created_at=NOW,
        ended_at=None if state == "active" else NOW,
    )
    session.add(row)
    await session.flush()
    return row


async def _disliked(session: AsyncSession, movie: Movie, key: str) -> Exemplar:
    event = PreferenceEvent(
        movie_id=movie.id, action="reject", exposed=[], context={}, idempotency_key=key
    )
    session.add(event)
    await session.flush()
    row = Exemplar(
        movie_id=movie.id,
        polarity="negative",
        weight=1.0,
        source="feedback",
        event_id=event.id,
        source_file=f"{key}.jpg",
        state="active",
        sha256=_sha(key),
        file_name=f"{_sha(key)}.jpg",
        created_at=NOW,
    )
    session.add(row)
    await session.flush()
    return row


async def _profile(session: AsyncSession, sha: str, rows: int) -> int:
    row = await rebuild.register(
        session,
        sha256=sha,
        revision="0" * 64,
        source="seed",
        positives=rows,
        negatives=0,
        movie_ids=[],
        file_name=f"{sha}.npz",
    )
    await session.flush()
    return row.id


def _write_map(
    profile_sha: str,
    liked_keys: list[str],
    disliked_names: list[str],
    groups: list[int] | None = None,
    built_at: datetime = NOW,
) -> Path:
    n = len(liked_keys) + len(disliked_names)
    k = min(8, n - 1)
    darkness = np.linspace(0.1, 0.9, n)
    darkness[len(liked_keys) :] = np.nan
    data = map_file.MapFile(
        profile_sha256=profile_sha,
        model_name=MODEL,
        built_at=built_at,
        method="umap",
        fallback=None,
        started_from=None,
        poster_sha256s=[_sha(key) for key in liked_keys] + [""] * len(disliked_names),
        poster_names=[f"{key}.png" for key in liked_keys] + disliked_names,
        liked=np.asarray([True] * len(liked_keys) + [False] * len(disliked_names)),
        pos2=np.column_stack([np.linspace(-1, 1, n), np.linspace(1, -1, n) / 3]),
        pos3=np.column_stack([np.linspace(-1, 1, n), np.zeros(n), np.linspace(0, 0.5, n)]),
        groups=np.asarray(groups if groups is not None else [-1] * n, dtype=np.int64),
        nearest=np.asarray([[(i + j + 1) % n for j in range(k)] for i in range(n)]),
        nearest_similarity=np.tile(np.linspace(0.9, 0.5, k), (n, 1)),
        measures={
            "darkness": darkness,
            "global_colorfulness": np.full(n, 40.123456),
            "aesthetic": np.full(n, 5.0),
            "face_count": np.full(n, np.nan),
        },
    )
    return map_file.write(map_file.map_path(profile_sha), data)


async def _library(session: AsyncSession) -> dict:
    """Six movies with liked posters, one also disliked; the active profile; and a map with a
    row tied to nothing."""
    titles = [
        ("Alien", ["Horror", "Science Fiction"]),
        ("Heat", ["Crime", "Thriller"]),
        ("Ran", ["Drama"]),
        ("Brazil", ["Comedy"]),
        ("Ghost", []),
        ("Halloween", ["Horror"]),
    ]
    movies = [await _movie(session, i + 1, t, g) for i, (t, g) in enumerate(titles)]
    liked = [await _liked(session, m, m.title) for m in movies]
    disliked = await _disliked(session, movies[0], "hated")
    sha = "a" * 64
    profile_id = await _profile(session, sha, rows=6)
    await session.commit()
    _write_map(
        sha,
        [m.title for m in movies] + ["nobody"],
        [disliked.file_name],
        groups=[0, 0, 1, 1, 0, 0, 1, 1],
    )
    return {"movies": movies, "liked": liked, "disliked": disliked, "sha": sha, "id": profile_id}


@pytest.mark.parametrize(
    ("method", "path"), [("GET", "/api/taste/map"), ("POST", "/api/taste/map")]
)
async def test_both_routes_need_the_key(
    offline_client: AsyncClient, api_key: str, method: str, path: str
) -> None:
    assert (await offline_client.request(method, path)).status_code == 401
    wrong = await offline_client.request(method, path, headers={"X-Api-Key": "wrong"})
    assert wrong.status_code == 401
    query = await offline_client.request(method, path, params={"api_key": api_key})
    assert query.status_code == 401


async def test_no_profile_and_too_few_posters(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    answer = (await client.get("/api/taste/map", headers=headers)).json()
    assert answer["state"] == "no_profile" and answer["points"] == []
    refused = await client.post("/api/taste/map", headers=headers, json={"fresh": False})
    assert refused.status_code == 409 and refused.json()["detail"] == "No taste profile exists"

    await _profile(db_session, "b" * 64, rows=4)
    await db_session.commit()
    answer = (await client.get("/api/taste/map", headers=headers)).json()
    assert answer["state"] == "too_few"
    refused = await client.post("/api/taste/map", headers=headers)
    assert refused.status_code == 409 and refused.json()["detail"] == (
        "Posters in the taste profile: 4 · Minimum for a map: 5"
    )


async def test_none_then_queued_then_the_same_job_again(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    await _profile(db_session, "c" * 64, rows=40)
    await db_session.commit()
    answer = (await client.get("/api/taste/map", headers=headers)).json()
    assert (answer["state"], answer["job"]) == ("none", None)

    first = await client.post("/api/taste/map", headers=headers, json={"fresh": True})
    assert first.status_code == 202
    job = first.json()
    assert job["kind"] == "taste_map" and job["state"] == "queued"
    assert job["payload"] == {"profile_sha256": "c" * 64, "fresh": True}
    again = await client.post("/api/taste/map", headers=headers, json={"fresh": False})
    assert again.status_code == 200 and again.json()["id"] == job["id"]

    answer = (await client.get("/api/taste/map", headers=headers)).json()
    assert answer["state"] == "none" and answer["job"]["id"] == job["id"]


async def test_a_ready_map_is_tied_to_exemplars_and_joined(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    lib = await _library(db_session)
    response = await client.get("/api/taste/map", headers=headers)
    answer = response.json()

    assert response.status_code == 200
    assert (answer["state"], answer["current"], answer["method"]) == ("ready", True, "umap")
    assert answer["profile_id"] == lib["id"] and answer["left_out"] == 1
    assert answer["built_at"].startswith("2026-11-29T12:00:00")
    points = {p["title"] + (" (disliked)" if not p["liked"] else ""): p for p in answer["points"]}
    assert len(points) == 7  # six liked, one disliked; "nobody" is tied to nothing
    alien = points["Alien"]
    assert alien["exemplar_id"] == lib["liked"][0].id and alien["movie_id"] == lib["movies"][0].id
    assert (alien["year"], alien["genres"], alien["source"]) == (
        2001,
        ["Horror", "Science Fiction"],
        "seed",
    )
    assert alien["image_url"] == f"/api/taste/exemplars/{lib['liked'][0].id}/image"
    assert alien["pos2"] == [-1.0, 0.3333] and len(alien["pos3"]) == 3
    assert alien["measures"] == {
        "darkness": 0.1,
        "global_colorfulness": 40.1235,
        "aesthetic": 5.0,
        "face_count": None,
    }
    # Nearest, by exemplar id; the row tied to nothing is not named.
    ids = {p["exemplar_id"] for p in answer["points"]}
    for point in answer["points"]:
        assert all(n["exemplar_id"] in ids for n in point["nearest"])
        assert point["exemplar_id"] not in [n["exemplar_id"] for n in point["nearest"]]
    assert alien["nearest"][0] == {"exemplar_id": lib["liked"][1].id, "similarity": 0.9}
    hated = points["Alien (disliked)"]
    assert hated["exemplar_id"] == lib["disliked"].id and hated["source"] == "feedback"
    assert hated["event_id"] == lib["disliked"].event_id and hated["state"] == "active"
    assert (alien["event_id"], alien["state"], alien["ended_by_event_id"]) == (None, "active", None)
    assert hated["measures"]["darkness"] is None
    assert hated["landing"] is None and answer["evaluation"] is None
    # Groups are named from their liked members' first genres; sizes count the points.
    assert answer["groups"] == [
        {"id": 0, "name": "Horror and Crime", "size": 4},
        {"id": 1, "name": "Comedy and Drama", "size": 3},
    ]


async def test_the_join_follows_a_changed_title_and_an_evaluation(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    lib = await _library(db_session)
    first = await client.get("/api/taste/map", headers=headers)
    etag = first.headers["etag"]

    await db_session.execute(
        update(Movie).where(Movie.id == lib["movies"][1].id).values(title="Heat (1995 cut)")
    )
    batch = Job(kind="batch", job_class="batch", state="succeeded", finished_at=NOW)
    db_session.add(batch)
    await db_session.flush()
    evaluation = Evaluation(
        job_id=batch.id, profile_sha256=lib["sha"], scorer="weighted", movies=2, queued=2
    )
    db_session.add(evaluation)
    await db_session.flush()
    db_session.add_all(
        [
            EvaluationResult(
                evaluation_id=evaluation.id,
                movie_id=lib["movies"][0].id,
                outcome="ranked",
                match_file="a.jpg",
                rank=3,
                ranked_count=9,
                card=2,
                cards=6,
                pick_is_match=False,
                same_design=False,
            ),
            EvaluationResult(
                evaluation_id=evaluation.id,
                movie_id=lib["movies"][2].id,
                outcome="gated",
                match_file="b.jpg",
                stage="ocr",
                reason="text_heavy",
            ),
        ]
    )
    await db_session.commit()

    answer = await client.get("/api/taste/map", headers={**headers, "If-None-Match": etag})
    assert answer.status_code == 200 and answer.headers["etag"] != etag
    points = {(p["movie_id"], p["liked"]): p for p in answer.json()["points"]}
    assert points[(lib["movies"][1].id, True)]["title"] == "Heat (1995 cut)"
    assert points[(lib["movies"][0].id, True)]["landing"] == {
        "outcome": "ranked",
        "card": 2,
        "same_design": False,
    }
    assert points[(lib["movies"][0].id, False)]["landing"] is None  # the disliked poster
    assert points[(lib["movies"][2].id, True)]["landing"]["outcome"] == "gated"
    assert points[(lib["movies"][3].id, True)]["landing"] is None
    assert answer.json()["evaluation"]["id"] == evaluation.id


async def test_the_etag_answers_304_while_nothing_changed(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    await _library(db_session)
    first = await client.get("/api/taste/map", headers=headers)
    etag = first.headers["etag"]
    assert first.headers["cache-control"] == "private, no-cache"

    same = await client.get("/api/taste/map", headers={**headers, "If-None-Match": etag})
    assert same.status_code == 304 and same.headers["etag"] == etag and same.content == b""
    weak = await client.get("/api/taste/map", headers={**headers, "If-None-Match": f"W/{etag}"})
    assert weak.status_code == 304
    other = await client.get("/api/taste/map", headers={**headers, "If-None-Match": '"other"'})
    assert other.status_code == 200


async def test_an_active_exemplar_is_preferred_and_a_map_with_no_groups_says_so(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    movies = [await _movie(db_session, i + 1, f"M{i}", ["Drama"]) for i in range(5)]
    old = await _liked(db_session, movies[0], "M0", state="superseded")
    active = await _liked(db_session, movies[0], "M0")
    for movie in movies[1:]:
        await _liked(db_session, movie, movie.title)
    await _profile(db_session, "d" * 64, rows=5)
    await db_session.commit()
    _write_map("d" * 64, [m.title for m in movies], [])

    answer = (await client.get("/api/taste/map", headers=headers)).json()
    ids = [p["exemplar_id"] for p in answer["points"]]
    assert active.id in ids and old.id not in ids
    assert answer["groups"] == [] and all(p["group"] is None for p in answer["points"])


async def test_an_older_map_is_shown_while_the_active_profiles_is_built(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    lib = await _library(db_session)
    old_id = lib["id"]
    await _profile(db_session, "e" * 64, rows=6)
    await db_session.commit()

    answer = (await client.get("/api/taste/map", headers=headers)).json()
    assert (answer["state"], answer["current"], answer["profile_id"]) == ("ready", False, old_id)
    assert len(answer["points"]) == 7

    # A build that failed after the map shown was built is shown with its reason; one that
    # failed before it is not.
    later = Job(
        kind="taste_map",
        job_class="maintenance",
        state="failed",
        error="The taste map process died (signal 9, SIGKILL)",
        finished_at=NOW + timedelta(minutes=5),
        payload={"profile_sha256": "e" * 64, "fresh": False},
    )
    db_session.add(later)
    await db_session.commit()
    answer = (await client.get("/api/taste/map", headers=headers)).json()
    assert answer["job"]["id"] == later.id and "SIGKILL" in answer["job"]["error"]

    later.finished_at = NOW - timedelta(minutes=5)
    await db_session.commit()
    answer = (await client.get("/api/taste/map", headers=headers)).json()
    assert answer["job"] is None


async def test_a_map_of_another_model_is_no_map(
    client: AsyncClient, db_session: AsyncSession, headers: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = await _library(db_session)
    os.utime(map_file.map_path(lib["sha"]))
    monkeypatch.setattr(pipeline_settings, "AI_MODEL", "another-model")
    map_view._cache.clear()
    answer = (await client.get("/api/taste/map", headers=headers)).json()
    assert answer["state"] == "none"


def test_group_names_take_the_next_genre_on_a_clash_and_then_a_number() -> None:
    names = map_view.group_names(
        {
            0: [["Horror"], ["Horror"], ["Thriller"]],
            1: [["Horror"], ["Thriller"], ["Horror"], ["Comedy"]],
            2: [["Horror"], ["Horror"], ["Thriller"]],
            3: [[], []],
            4: [["Drama", "War"]],
            5: [["Drama"]],
        }
    )
    assert names == {
        0: "Horror and Thriller",
        1: "Horror and Comedy",
        2: "Horror",
        3: "Group 4",
        4: "Drama",
        5: "Drama 6",
    }
