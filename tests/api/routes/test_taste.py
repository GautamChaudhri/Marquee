"""The review, feedback, exemplar, and taste routes against the test database."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import settings
from marquee.db.models import (
    Artwork,
    Exemplar,
    Job,
    Movie,
    PosterRun,
    RunCandidate,
    TasteProfile,
)
from marquee.jobs.handlers.poster_run import POSTER_RUN_MASKED, enqueue_run
from marquee.jobs.queue import enqueue

NOW = datetime(2026, 11, 24, tzinfo=UTC)

ROUTES = [
    ("GET", "/api/review"),
    ("POST", "/api/runs/1/feedback"),
    ("GET", "/api/runs/1/feedback"),
    ("POST", "/api/feedback/1/revoke"),
    ("GET", "/api/feedback"),
    ("GET", "/api/taste"),
    ("POST", "/api/taste/rebuild"),
    ("GET", "/api/taste/seed/preview"),
    ("POST", "/api/taste/seed"),
    ("GET", "/api/taste/exemplars"),
    ("GET", "/api/taste/exemplars/1/image"),
    ("GET", "/api/taste/exemplars?q=alien&source=seed"),
    ("GET", "/api/taste/exemplars/1/image?width=160"),
    ("POST", "/api/taste/exemplars/1/remove"),
]


@pytest.fixture
def headers(api_key: str) -> dict[str, str]:
    return {"X-Api-Key": api_key}


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    return tmp_path / "data"


@pytest.fixture
async def registered_profile(db_session: AsyncSession) -> None:
    """A taste profile was built here, so a changed set of training posters is rebuilt from."""
    db_session.add(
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
    await db_session.commit()


async def _run(session: AsyncSession, data_dir: Path, title: str = "Alpha", n: int = 1) -> dict:
    movie = Movie(
        radarr_id=n,
        title=title,
        sort_title=title.lower(),
        year=2001,
        radarr_path=f"/radarr/movies/{title}",
        has_file=True,
        is_present=True,
        last_seen_at=NOW,
    )
    session.add(movie)
    await session.flush()
    run = PosterRun(
        movie_id=movie.id, state="completed", run_folder=f"0000000{n}-run", started_at=NOW
    )
    session.add(run)
    await session.flush()
    folder = data_dir / "runs" / run.run_folder
    folder.mkdir(parents=True)
    ids = {"movie": movie.id, "run": run.id}
    ledger = []
    for rank in (1, 2, 3):
        data = f"{title} {rank}".encode()
        (folder / f"r{rank}.jpg").write_bytes(data)
        row = RunCandidate(
            run_id=run.id,
            source_file=f"r{rank}.jpg",
            sha256=hashlib.sha256(data).hexdigest(),
            rank=rank,
            final_score=1 - rank / 10,
            is_pick=rank == 1,
        )
        session.add(row)
        await session.flush()
        ids[f"r{rank}"] = row.id
        ledger.append({"orig_filename": f"r{rank}.jpg", "normalized_features": {"knn_sim": rank}})
    (folder / "pipeline_run.json").write_text(
        json.dumps({"diagnostic_ledger": {"candidates": ledger}})
    )
    await session.commit()
    return ids


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_every_review_route_needs_the_key(
    offline_client: AsyncClient, api_key: str, method: str, path: str
) -> None:
    assert (await offline_client.request(method, path)).status_code == 401
    wrong = await offline_client.request(method, path, headers={"X-Api-Key": "wrong"})
    assert wrong.status_code == 401
    query = await offline_client.request(method, path, params={"api_key": api_key})
    assert query.status_code == 401


async def test_feedback_is_recorded_once_per_key(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    data_dir: Path,
    registered_profile: None,
) -> None:
    ids = await _run(db_session, data_dir)
    body = {
        "action": "rank",
        "order": [ids["r3"], ids["r1"]],
        "hated": [ids["r2"]],
        "idempotency_key": "ui-1",
    }
    first = await client.post(f"/api/runs/{ids['run']}/feedback", headers=headers, json=body)
    again = await client.post(f"/api/runs/{ids['run']}/feedback", headers=headers, json=body)

    assert first.status_code == 201, first.text
    assert again.status_code == 200
    assert again.json() == first.json()
    result = first.json()
    assert result["event"]["action"] == "rank"
    assert result["event"]["context"] == {
        "order": ["r3.jpg", "r1.jpg"],
        "hated": ["r2.jpg"],
        "selected_candidate": "r3.jpg",
    }
    assert [row["candidate_id"] for row in result["event"]["exposed"]] == [
        "r1.jpg",
        "r2.jpg",
        "r3.jpg",
    ]
    created = result["exemplars"]["created"]
    assert [(e["polarity"], e["source_file"]) for e in created] == [
        ("positive", "r3.jpg"),
        ("negative", "r2.jpg"),
    ]
    assert result["jobs"]["deploy"] is not None and result["jobs"]["rebuild"] is not None
    assert str(data_dir) not in first.text and "/radarr" not in first.text

    listed = (await client.get(f"/api/runs/{ids['run']}/feedback", headers=headers)).json()
    assert [e["id"] for e in listed["items"]] == [result["event"]["id"]]
    detail = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()
    assert (detail["blind"], detail["reviewed"]) == (None, True)
    assert (await client.get("/api/review", headers=headers)).json() == {
        "items": [],
        "running": 0,
        "queued": 0,
    }

    image = await client.get(created[0]["image_url"], headers=headers)
    assert image.status_code == 200 and image.content == b"Alpha 3"
    etag = image.headers["etag"]
    assert etag.strip('"') == created[0]["sha256"]
    cached = await client.get(created[0]["image_url"], headers={**headers, "If-None-Match": etag})
    assert cached.status_code == 304

    exemplars = (
        await client.get("/api/taste/exemplars", headers=headers, params={"polarity": "negative"})
    ).json()
    assert exemplars["total"] == 1 and exemplars["items"][0]["source_file"] == "r2.jpg"
    (data_dir / "ml" / "exemplars" / f"{created[0]['sha256']}.jpg").write_bytes(b"changed")
    assert (await client.get(created[0]["image_url"], headers=headers)).status_code == 404
    assert (await client.get("/api/taste/exemplars/999/image", headers=headers)).status_code == 404


async def test_feedback_refusals(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    ids = await _run(db_session, data_dir)
    url = f"/api/runs/{ids['run']}/feedback"

    async def post(path: str, body: dict) -> int:
        return (await client.post(path, headers=headers, json=body)).status_code

    assert (
        await post("/api/runs/999/feedback", {"action": "approval", "idempotency_key": "a"}) == 404
    )
    assert (
        await post(url, {"action": "override", "candidate_id": 999, "idempotency_key": "b"}) == 404
    )
    for malformed in (
        {"action": "approval"},
        {"action": "approval", "idempotency_key": ""},
        {"action": "hate", "idempotency_key": "c"},
        {"action": "override", "idempotency_key": "c"},
        {"action": "rank", "idempotency_key": "c"},
        {"action": "approval", "hated": [ids["r2"]], "idempotency_key": "c"},
        {"action": "approval", "idempotency_key": "c", "path": "/etc"},
    ):
        assert await post(url, malformed) == 422, malformed

    newer = PosterRun(
        movie_id=ids["movie"], state="completed", run_folder="00000009-newer", started_at=NOW
    )
    db_session.add(newer)
    await db_session.commit()
    refused = await client.post(
        url, headers=headers, json={"action": "approval", "idempotency_key": "d"}
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        f"Run {ids['run']} is not the latest run of Alpha. Answer run {newer.id}."
    )


async def test_revoke(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    data_dir: Path,
    registered_profile: None,
) -> None:
    ids = await _run(db_session, data_dir)
    made = await client.post(
        f"/api/runs/{ids['run']}/feedback",
        headers=headers,
        json={"action": "approval", "deploy": False, "idempotency_key": "a"},
    )
    event_id = made.json()["event"]["id"]
    assert made.json()["jobs"]["deploy"] is None

    first = await client.post(f"/api/feedback/{event_id}/revoke", headers=headers)
    again = await client.post(f"/api/feedback/{event_id}/revoke", headers=headers)

    assert first.status_code == 201 and again.status_code == 200
    assert first.json()["event"]["revokes_event_id"] == event_id
    assert [e["state"] for e in first.json()["exemplars"]["ended"]] == ["revoked"]
    assert first.json()["jobs"]["rebuild"] is not None
    revoke_id = first.json()["event"]["id"]
    listed = (await client.get(f"/api/runs/{ids['run']}/feedback", headers=headers)).json()
    assert [(e["id"], e["revoked_by"]) for e in listed["items"]] == [
        (event_id, revoke_id),
        (revoke_id, None),
    ]
    other = await client.post(
        f"/api/feedback/{event_id}/revoke", headers=headers, json={"idempotency_key": "x"}
    )
    assert other.status_code == 409 and "is already undone" in other.json()["detail"]
    assert (
        await client.post(f"/api/feedback/{revoke_id}/revoke", headers=headers)
    ).status_code == 409
    assert (await client.post("/api/feedback/999/revoke", headers=headers)).status_code == 404
    assert (await client.get("/api/runs/999/feedback", headers=headers)).status_code == 404
    pending = (await client.get("/api/review", headers=headers)).json()["items"]
    assert [p["run_id"] for p in pending] == [ids["run"]]


async def test_stop_learning_from_an_exemplar_and_undo_it(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marquee.config import pipeline_settings

    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", 1)
    alpha = await _run(db_session, data_dir)
    beta = await _run(db_session, data_dir, "Beta", 2)
    for ids in (alpha, beta):
        made = await client.post(
            f"/api/runs/{ids['run']}/feedback",
            headers=headers,
            json={"action": "approval", "deploy": False, "idempotency_key": f"a{ids['run']}"},
        )
        assert made.status_code == 201, made.text
    exemplar_id = made.json()["exemplars"]["created"][0]["id"]
    url = f"/api/taste/exemplars/{exemplar_id}/remove"

    first = await client.post(url, headers=headers, json={"idempotency_key": "rm-1"})
    again = await client.post(url, headers=headers, json={"idempotency_key": "rm-1"})

    assert first.status_code == 201, first.text
    assert again.status_code == 200
    # The removal's revision is the one Alpha's answer already queued a rebuild of, so the
    # queue handed that job back; a replay finds jobs by the event id they carry, and so
    # names none. Feedback replays have always worked this way.
    assert {k: v for k, v in again.json().items() if k != "jobs"} == {
        k: v for k, v in first.json().items() if k != "jobs"
    }
    result = first.json()
    event = result["event"]
    assert event["action"] == "remove" and event["run_id"] is None and event["exposed"] == []
    assert event["context"]["exemplar_id"] == exemplar_id
    assert [(e["id"], e["state"]) for e in result["exemplars"]["ended"]] == [
        (exemplar_id, "removed")
    ]
    assert result["exemplars"]["ended"][0]["ended_by_event_id"] == event["id"]
    assert result["jobs"]["deploy"] is None and result["jobs"]["rebuild"] is not None
    listed = (await client.get("/api/taste/exemplars?state=removed", headers=headers)).json()
    assert [e["id"] for e in listed["items"]] == [exemplar_id]
    status = (await client.get("/api/taste", headers=headers)).json()
    assert status["exemplars"]["removed"] == {"positive": 1}
    feed = (await client.get("/api/feedback", headers=headers)).json()["items"]
    assert (feed[0]["action"], feed[0]["run_id"], feed[0]["title"]) == ("remove", None, "Beta")
    # The run's own events and the review queue do not see it.
    run_events = (await client.get(f"/api/runs/{beta['run']}/feedback", headers=headers)).json()
    assert [e["action"] for e in run_events["items"]] == ["approval"]

    refused = await client.post(url, headers=headers, json={"idempotency_key": "rm-2"})
    assert (
        refused.status_code == 409 and "is no longer a training poster" in refused.json()["detail"]
    )
    alpha_exemplar = (
        await client.get(f"/api/taste/exemplars?movie_id={alpha['movie']}", headers=headers)
    ).json()["items"][0]["id"]
    too_few = await client.post(
        f"/api/taste/exemplars/{alpha_exemplar}/remove",
        headers=headers,
        json={"idempotency_key": "rm-3"},
    )
    assert too_few.status_code == 409
    assert (
        "At least 1 liked training posters are required, and there are 1"
        in too_few.json()["detail"]
    )
    missing = await client.post(
        "/api/taste/exemplars/999/remove", headers=headers, json={"idempotency_key": "rm-4"}
    )
    assert missing.status_code == 404
    no_key = await client.post(url, headers=headers, json={})
    assert no_key.status_code == 422

    undone = await client.post(f"/api/feedback/{event['id']}/revoke", headers=headers)
    assert undone.status_code == 201, undone.text
    assert [e["id"] for e in undone.json()["exemplars"]["reactivated"]] == [exemplar_id]
    assert undone.json()["jobs"]["rebuild"] is not None
    feed = (await client.get("/api/feedback", headers=headers)).json()["items"]
    assert (feed[1]["id"], feed[1]["revoked_by"]) == (event["id"], undone.json()["event"]["id"])


async def test_taste_status_and_rebuild(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    status = await client.get("/api/taste", headers=headers)
    assert status.status_code == 200
    body = status.json()
    assert body["profile"] is None and body["rebuild_due"] is False
    assert body["agreement"]["blind"] == {"reviewed": 0, "agreed": 0, "top3": 0, "percent": None}
    assert body["residual"] == {
        "subjects": 0,
        "pairs": 0,
        "min_subjects": 25,
        "min_pairs": 200,
        "trained": False,
        "scorer": "auto",
        "in_use": False,
        "why": "Not trained yet · Next training: Next rebuild",
        "active": None,
        "last_training": None,
        "missing": {"subjects": 25, "pairs": 200},
    }
    assert body["evaluation"] == {"latest": None, "previous": None, "running": None}
    first = await client.post("/api/taste/rebuild", headers=headers, json={"force": True})
    again = await client.post("/api/taste/rebuild", headers=headers)
    assert first.status_code == 202 and again.status_code == 200
    assert first.json()["kind"] == "taste_rebuild" and again.json()["id"] == first.json()["id"]
    assert first.json()["payload"]["force"] is True


async def test_no_rebuild_is_due_under_the_minimum_of_a_first_profile(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marquee.config import pipeline_settings

    movie = Movie(
        radarr_id=1,
        title="Heat",
        sort_title="heat",
        radarr_path="/radarr/Heat",
        has_file=True,
        last_seen_at=NOW,
    )
    db_session.add(movie)
    await db_session.flush()
    db_session.add(
        Exemplar(
            movie_id=movie.id,
            polarity="positive",
            weight=1.0,
            source="seed",
            state="active",
            sha256="a" * 64,
            file_name=f"{'a' * 64}.png",
            staged_name="Heat.png",
            created_at=NOW,
        )
    )
    await db_session.commit()
    for minimum, due in ((2, False), (1, True)):
        monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", minimum)
        body = (await client.get("/api/taste", headers=headers)).json()
        assert (body["profile"], body["rebuild_due"]) == (None, due)
    preview = (await client.get("/api/taste/seed/preview", headers=headers)).json()
    assert preview["refusal"] == "Training posters: 1 · Taste profile: Not built"


async def test_the_seed_preview_says_what_it_reads_and_the_seed_is_queued_once(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import PurePosixPath

    from marquee.config import pipeline_settings
    from marquee.fs.paths import PathMapper, RootMapping
    from marquee.jobs.handlers import taste_seed
    from marquee.taste import seed

    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_DIR", data_dir / "ml" / "seed")
    monkeypatch.setattr(seed, "missing_models", lambda models=None: [])

    async def mapper(_session: AsyncSession) -> PathMapper:
        return PathMapper([RootMapping(PurePosixPath("/radarr"), data_dir)])

    monkeypatch.setattr(taste_seed.library_folders, "mapper", mapper)

    empty = await client.get("/api/taste/seed/preview", headers=headers)
    assert empty.status_code == 200
    assert empty.json() == {
        "posters": 0,
        "movie_ids": [],
        "staged": None,
        "exemplars": 0,
        "refusal": "Library not synced yet",
        "job": None,
    }
    refused = await client.post("/api/taste/seed", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Library not synced yet"

    ids = []
    for n, title in enumerate(["Heat (1995)", "Alien (1979)"], start=1):
        movie = Movie(
            radarr_id=n,
            title=title,
            sort_title=title.lower(),
            radarr_path=f"/radarr/{title}",
            has_file=True,
            last_seen_at=NOW,
        )
        db_session.add(movie)
        await db_session.flush()
        ids.append(movie.id)
        db_session.add(
            Artwork(
                movie_id=movie.id,
                artwork_kind="poster",
                file_name="poster.jpg",
                sha256=f"{n}" * 64,
                size_bytes=1,
                file_modified_at=NOW,
                origin="library",
                first_seen_at=NOW,
                last_seen_at=NOW,
            )
        )
    await db_session.commit()

    ready = (await client.get("/api/taste/seed/preview", headers=headers)).json()
    assert (ready["posters"], ready["movie_ids"], ready["refusal"]) == (2, ids[::-1], None)
    first = await client.post("/api/taste/seed", headers=headers)
    again = await client.post("/api/taste/seed", headers=headers)
    assert first.status_code == 202 and again.status_code == 200
    assert first.json()["kind"] == "taste_seed" and again.json()["id"] == first.json()["id"]
    following = (await client.get("/api/taste/seed/preview", headers=headers)).json()
    assert following["job"]["id"] == first.json()["id"]
    assert following["job"]["state"] == "queued"


async def test_an_exemplar_says_whose_it_is_and_what_ended_it(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    ids = await _run(db_session, data_dir, title="Alpha")
    first = await client.post(
        f"/api/runs/{ids['run']}/feedback",
        headers=headers,
        json={
            "action": "override",
            "candidate_id": ids["r2"],
            "deploy": False,
            "idempotency_key": "a",
        },
    )
    second = await client.post(
        f"/api/runs/{ids['run']}/feedback",
        headers=headers,
        json={
            "action": "override",
            "candidate_id": ids["r3"],
            "deploy": False,
            "idempotency_key": "b",
        },
    )
    first_event, second_event = first.json()["event"]["id"], second.json()["event"]["id"]
    ended = second.json()["exemplars"]["ended"]
    assert [(e["source_file"], e["ended_by_event_id"]) for e in ended] == [("r2.jpg", second_event)]
    created = second.json()["exemplars"]["created"][0]
    assert (created["title"], created["year"], created["ended_by_event_id"]) == (
        "Alpha",
        2001,
        None,
    )

    items = (await client.get("/api/taste/exemplars", headers=headers)).json()["items"]
    by_file = {item["source_file"]: item for item in items}
    assert by_file["r2.jpg"]["state"] == "superseded"
    assert by_file["r2.jpg"]["ended_by_event_id"] == second_event
    assert by_file["r2.jpg"]["event_id"] == first_event
    assert by_file["r3.jpg"]["ended_by_event_id"] is None
    for item in items:
        assert (item["title"], item["year"]) == ("Alpha", 2001)
        assert datetime.fromisoformat(item["updated_at"])
    # Ended by the second event, in a later transaction than the one that made it.
    assert datetime.fromisoformat(by_file["r2.jpg"]["updated_at"]) > datetime.fromisoformat(
        by_file["r2.jpg"]["created_at"]
    )


async def test_the_review_queue_carries_its_pictures(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    with_poster = await _run(db_session, data_dir, title="Alpha", n=1)
    without = await _run(db_session, data_dir, title="Beta", n=2)
    sha = "a" * 64
    db_session.add(
        Artwork(
            movie_id=with_poster["movie"],
            artwork_kind="poster",
            file_name="poster.jpg",
            sha256=sha,
            size_bytes=1234,
            file_modified_at=NOW,
            origin="library",
            first_seen_at=NOW,
            last_seen_at=NOW,
        )
    )
    # Beta's pick was never downloaded: it has no picture to show.
    pick = await db_session.get(RunCandidate, without["r1"])
    assert pick is not None
    pick.sha256 = None
    await db_session.commit()

    items = (await client.get("/api/review", headers=headers)).json()["items"]
    by_title = {item["title"]: item for item in items}
    assert by_title["Alpha"]["poster"] == {
        "file_name": "poster.jpg",
        "sha256": sha,
        "size_bytes": 1234,
        "origin": "library",
        "url": f"/api/movies/{with_poster['movie']}/poster",
        "version": sha[:12],
    }
    assert by_title["Alpha"]["pick_image_url"] == (
        f"/api/runs/{with_poster['run']}/candidates/{with_poster['r1']}/image"
    )
    assert by_title["Beta"]["poster"] is None
    assert by_title["Beta"]["pick_image_url"] is None
    picture = await client.get(by_title["Alpha"]["pick_image_url"], headers=headers)
    assert picture.status_code == 200 and picture.content == b"Alpha 1"


async def _review(client: AsyncClient, headers: dict) -> tuple[dict[str, int], int, int]:
    """The review list as {title: run id}, and how many movies it says have a run in progress
    and a run queued. The summary must say the same of the same moment."""
    body = (await client.get("/api/review", headers=headers)).json()
    summary = (await client.get("/api/review/summary", headers=headers)).json()
    assert summary == {
        "awaiting": len(body["items"]),
        "running": body["running"],
        "queued": body["queued"],
    }
    listed = {item["title"]: item["run_id"] for item in body["items"]}
    return listed, body["running"], body["queued"]


async def _set_state(session: AsyncSession, job: Job, state: str) -> None:
    job.state = state
    if state != "queued":
        job.started_at = NOW
    if state in ("succeeded", "failed", "cancelled"):
        job.finished_at = NOW
    await session.commit()


async def test_a_movie_being_run_again_leaves_the_review_list_until_its_run_finishes(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    alpha = await _run(db_session, data_dir, title="Alpha", n=1)
    beta = await _run(db_session, data_dir, title="Beta", n=2)
    gamma = await _run(db_session, data_dir, title="Gamma", n=3)
    assert await _review(client, headers) == (
        {"Alpha": alpha["run"], "Beta": beta["run"], "Gamma": gamma["run"]},
        0,
        0,
    )

    queued, _ = await enqueue_run(db_session, alpha["movie"])
    running, _ = await enqueue_run(db_session, beta["movie"])
    await _set_state(db_session, running, "running")
    # Its run record is started as the job runs, and is not yet complete.
    db_session.add(
        PosterRun(
            movie_id=beta["movie"],
            job_id=running.id,
            state="running",
            run_folder="00000009-beta",
            started_at=NOW,
        )
    )
    await db_session.commit()
    # Left out, counted; the old runs, their rows and folders, are untouched.
    assert await _review(client, headers) == ({"Gamma": gamma["run"]}, 1, 1)
    assert await db_session.get(PosterRun, alpha["run"]) is not None

    # Beta's run completes: its new run waits for a review, and only Alpha is still on its way.
    new_run = (
        await db_session.scalars(select(PosterRun).where(PosterRun.job_id == running.id))
    ).one()
    new_run.state = "completed"
    new_run.finished_at = NOW
    await _set_state(db_session, running, "succeeded")
    assert await _review(client, headers) == (
        {"Beta": new_run.id, "Gamma": gamma["run"]},
        0,
        1,
    )

    # Alpha's rerun fails: its old run, never answered, waits again.
    await _set_state(db_session, queued, "failed")
    assert await _review(client, headers) == (
        {"Alpha": alpha["run"], "Beta": new_run.id, "Gamma": gamma["run"]},
        0,
        0,
    )


async def test_a_reviewed_movie_run_again_is_counted_and_its_new_run_comes_back(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    alpha = await _run(db_session, data_dir, title="Alpha", n=1)
    answered = await client.post(
        f"/api/runs/{alpha['run']}/feedback",
        headers=headers,
        json={"action": "approval", "idempotency_key": "a", "deploy": False},
    )
    assert answered.status_code == 201
    assert await _review(client, headers) == ({}, 0, 0)

    job, _ = await enqueue_run(db_session, alpha["movie"])
    assert await _review(client, headers) == ({}, 0, 1)

    db_session.add(
        PosterRun(
            movie_id=alpha["movie"],
            job_id=job.id,
            state="completed",
            run_folder="00000009-alpha",
            started_at=NOW,
            finished_at=NOW,
        )
    )
    await _set_state(db_session, job, "succeeded")
    items, running, queued = await _review(client, headers)
    assert list(items) == ["Alpha"] and items["Alpha"] != alpha["run"]
    assert (running, queued) == (0, 0)


async def test_a_masked_run_and_a_finished_job_change_nothing_and_a_first_run_is_counted(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    alpha = await _run(db_session, data_dir, title="Alpha", n=1)
    beta = await _run(db_session, data_dir, title="Beta", n=2)
    # A blind evaluation's masked run of Alpha, queued and then running.
    masked, _ = await enqueue(db_session, POSTER_RUN_MASKED, {"movie_id": alpha["movie"]})
    await _set_state(db_session, masked, "running")
    # Runs of Beta that ended, each way a job can end.
    for state in ("succeeded", "failed", "cancelled"):
        job, _ = await enqueue_run(db_session, beta["movie"])
        await _set_state(db_session, job, state)
    # A first run of a movie with no completed run is on its way to the list too.
    first = Movie(
        radarr_id=9,
        title="Delta",
        sort_title="delta",
        year=2003,
        radarr_path="/radarr/movies/Delta",
        has_file=True,
        is_present=True,
        last_seen_at=NOW,
    )
    db_session.add(first)
    await db_session.commit()
    waiting = {"Alpha": alpha["run"], "Beta": beta["run"]}
    assert await _review(client, headers) == (waiting, 0, 0)
    job, _ = await enqueue_run(db_session, first.id)

    assert await _review(client, headers) == (waiting, 0, 1)
    await _set_state(db_session, job, "running")
    assert await _review(client, headers) == (waiting, 1, 0)


async def test_running_the_whole_review_list_again_empties_it(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    alpha = await _run(db_session, data_dir, title="Alpha", n=1)
    beta = await _run(db_session, data_dir, title="Beta", n=2)
    for ids in (alpha, beta):
        movie = await db_session.get(Movie, ids["movie"])
        assert movie is not None
        movie.tmdb_id = 1000 + ids["movie"]
        movie.tmdb_enriched_at = NOW
    await db_session.commit()

    # What the Review page's Rerun all sends: one batch naming every movie it lists.
    queued = await client.post(
        "/api/runs/batch",
        headers=headers,
        json={"movie_ids": [alpha["movie"], beta["movie"]]},
    )
    assert queued.status_code == 202 and queued.json()["queued"] == 2
    assert await _review(client, headers) == ({}, 0, 2)


async def test_feedback_is_listed_newest_first_with_its_movie(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    alpha = await _run(db_session, data_dir, title="Alpha", n=1)
    beta = await _run(db_session, data_dir, title="Beta", n=2)

    async def post(ids: dict, body: dict) -> int:
        answer = await client.post(
            f"/api/runs/{ids['run']}/feedback", headers=headers, json={"deploy": False, **body}
        )
        assert answer.status_code == 201
        return answer.json()["event"]["id"]

    approved = await post(alpha, {"action": "approval", "idempotency_key": "a"})
    ranked = await post(
        beta,
        {
            "action": "rank",
            "order": [beta["r2"], beta["r1"]],
            "hated": [beta["r3"]],
            "idempotency_key": "b",
        },
    )
    revoke = (await client.post(f"/api/feedback/{approved}/revoke", headers=headers)).json()
    revoke_id = revoke["event"]["id"]

    body = (await client.get("/api/feedback", headers=headers)).json()
    assert body["total"] == 3
    assert [(e["id"], e["action"], e["title"], e["revoked_by"]) for e in body["items"]] == [
        (revoke_id, "revoke", "Alpha", None),
        (ranked, "rank", "Beta", None),
        (approved, "approval", "Alpha", revoke_id),
    ]
    rank = body["items"][1]
    assert (rank["year"], rank["run_id"], rank["shown"]) == (2001, beta["run"], 3)
    assert rank["context"]["order"] == ["r2.jpg", "r1.jpg"]
    assert rank["context"]["hated"] == ["r3.jpg"]
    assert "exposed" not in rank
    assert body["items"][0]["revokes_event_id"] == approved

    only_beta = (
        await client.get("/api/feedback", headers=headers, params={"movie_id": beta["movie"]})
    ).json()
    assert [e["id"] for e in only_beta["items"]] == [ranked]
    second_page = (
        await client.get("/api/feedback", headers=headers, params={"page": 2, "page_size": 2})
    ).json()
    assert (second_page["total"], [e["id"] for e in second_page["items"]]) == (3, [approved])


# ── Blind evaluations ─────────────────────────────────────────────────────


async def _evaluable(session: AsyncSession, n: int = 1, *, profile: bool = True) -> int:
    """A movie a run accepts, with an active seed positive, and (once) an active profile
    built from the active exemplars."""
    from marquee.db.models import Exemplar, TasteProfile
    from marquee.taste import exemplars

    now = datetime(2026, 11, 24, tzinfo=UTC)
    movie = Movie(
        radarr_id=100 + n,
        title=f"Movie {n}",
        sort_title=f"movie {n}",
        year=2000 + n,
        radarr_path=f"/radarr/Movie {n}",
        has_file=True,
        tmdb_id=500 + n,
        tmdb_enriched_at=now,
        last_seen_at=now,
    )
    session.add(movie)
    await session.flush()
    sha = hashlib.sha256(f"poster {n}".encode()).hexdigest()
    session.add(
        Exemplar(
            movie_id=movie.id,
            polarity="positive",
            weight=1.0,
            source="seed",
            state="active",
            sha256=sha,
            file_name=f"{sha}.png",
            staged_name=f"Movie {n} ({2000 + n}).png",
        )
    )
    await session.flush()
    if profile:
        from sqlalchemy import update

        await session.execute(update(TasteProfile).values(is_active=False))
        session.add(
            TasteProfile(
                sha256=hashlib.sha256(f"profile {n}".encode()).hexdigest(),
                revision=await exemplars.revision(session),
                source="seed",
                positives=n,
                negatives=0,
                positive_movie_ids=[movie.id],
                file_name=f"{hashlib.sha256(f'profile {n}'.encode()).hexdigest()}.npz",
                is_active=True,
            )
        )
    await session.commit()
    return movie.id


async def test_an_evaluation_is_queued_once_and_refused_with_reasons(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    none = await client.post("/api/taste/evaluations", headers=headers)
    assert none.status_code == 409 and "No taste profile exists" in none.json()["detail"]
    first = await _evaluable(db_session, 1)
    second = await _evaluable(db_session, 2, profile=False)  # the profile lacks its exemplar
    due = await client.post("/api/taste/evaluations", headers=headers)
    assert due.status_code == 409 and "Rebuild it first." in due.json()["detail"]
    await _evaluable(db_session, 3)  # a profile of every active exemplar now

    unknown = await client.post(
        "/api/taste/evaluations", headers=headers, json={"movie_ids": [first, 999]}
    )
    assert unknown.status_code == 422 and (
        unknown.json()["detail"] == "Movies that cannot be evaluated: 1"
    )
    queued = await client.post("/api/taste/evaluations", headers=headers, json={"limit": 2})
    assert queued.status_code == 202
    body = queued.json()
    assert body["batch"]["kind"] == "batch"
    assert body["batch"]["payload"] == {"evaluation_id": body["evaluation"]["id"], "movies": 2}
    item = body["evaluation"]
    assert (item["movies"], item["queued"], item["state"], item["scorer"]) == (
        2,
        2,
        "running",
        "weighted",
    )
    assert item["progress"] == {"queued": 2}
    jobs = (
        await client.get("/api/jobs", headers=headers, params={"parent_id": body["batch"]["id"]})
    ).json()["items"]
    assert {job["kind"] for job in jobs} == {"poster_run_masked"}
    assert sorted(job["payload"]["movie_id"] for job in jobs) == [first, second]
    assert {job["payload"]["evaluation_id"] for job in jobs} == {item["id"]}

    busy = await client.post("/api/taste/evaluations", headers=headers)
    assert busy.status_code == 409 and "still running" in busy.json()["detail"]
    status = (await client.get("/api/taste", headers=headers)).json()["evaluation"]
    assert status["running"]["id"] == item["id"] and status["latest"] is None


async def test_the_headline_is_the_latest_evaluation_that_succeeded(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    from marquee.db.models import Evaluation, Job

    ids: dict[str, int] = {}
    for name in ("first", "second", "cancelled", "failed", "running"):
        state = name if name in ("cancelled", "failed", "running") else "succeeded"
        job = Job(kind="batch", job_class="batch", state=state)
        db_session.add(job)
        await db_session.flush()
        row = Evaluation(
            job_id=job.id, profile_sha256="a" * 64, scorer="weighted", movies=1, queued=1
        )
        db_session.add(row)
        await db_session.flush()
        ids[name] = row.id
    await db_session.commit()

    headline = (await client.get("/api/taste", headers=headers)).json()["evaluation"]
    assert headline["latest"]["id"] == ids["second"]
    assert headline["previous"]["id"] == ids["first"]
    assert headline["running"]["id"] == ids["running"]
    # The cancelled and the failed one are still listed and have their own pages.
    listing = (await client.get("/api/taste/evaluations", headers=headers)).json()
    assert {item["id"] for item in listing["items"]} == set(ids.values())
    cancelled = await client.get(f"/api/taste/evaluations/{ids['cancelled']}", headers=headers)
    assert cancelled.json()["state"] == "cancelled"


async def test_an_evaluations_results_carry_the_images_to_show(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    from marquee.db.models import Evaluation, EvaluationResult, Exemplar, Job

    movie_id = await _evaluable(db_session, 1)
    other_id = await _evaluable(db_session, 2)
    from sqlalchemy import select

    exemplar = await db_session.scalar(select(Exemplar).where(Exemplar.movie_id == movie_id))
    assert exemplar is not None
    job = Job(kind="batch", job_class="batch", state="succeeded", finished_at=datetime.now(UTC))
    db_session.add(job)
    await db_session.flush()
    row = Evaluation(job_id=job.id, profile_sha256="a" * 64, scorer="weighted", movies=3, queued=3)
    run = PosterRun(
        movie_id=movie_id,
        state="completed",
        run_folder="r",
        started_at=job.created_at or datetime.now(UTC),
        masked=True,
    )
    db_session.add_all([row, run])
    await db_session.flush()
    pick = RunCandidate(run_id=run.id, source_file="p.jpg", sha256="1" * 64, rank=1, is_pick=True)
    match = RunCandidate(run_id=run.id, source_file="m.jpg", sha256="2" * 64, rank=4)
    db_session.add_all([pick, match])
    db_session.add_all(
        [
            EvaluationResult(
                evaluation_id=row.id,
                movie_id=movie_id,
                exemplar_id=exemplar.id,
                exemplar_source="seed",
                run_id=run.id,
                outcome="ranked",
                matched_by="cosine",
                match_file="m.jpg",
                match_cosine=0.97,
                rank=4,
                ranked_count=16,
                card=3,
                cards=9,
                pick_file="p.jpg",
                pick_is_match=False,
                same_design=False,
            ),
            EvaluationResult(
                evaluation_id=row.id,
                movie_id=other_id,
                exemplar_source="seed",
                outcome="gated",
                match_file="g.jpg",
                stage="ocr",
                reason="text_heavy",
            ),
        ]
    )
    await db_session.commit()

    one = (await client.get(f"/api/taste/evaluations/{row.id}", headers=headers)).json()
    assert (one["state"], one["results"], one["not_run"]) == ("succeeded", 2, 1)
    seed = one["summary"]["seed"]
    assert (seed["evaluated"], seed["ranked"], seed["gated"], seed["top3"]) == (2, 1, 1, 1)
    assert seed["gated_by"] == {"ocr: text_heavy": 1}

    results = (await client.get(f"/api/taste/evaluations/{row.id}/results", headers=headers)).json()
    assert results["total"] == 2
    ranked = results["items"][0]
    assert (ranked["title"], ranked["outcome"], ranked["card"]) == ("Movie 1", "ranked", 3)
    assert ranked["exemplar_image_url"] == f"/api/taste/exemplars/{exemplar.id}/image"
    assert ranked["match_image_url"] == f"/api/runs/{run.id}/candidates/{match.id}/image"
    assert ranked["pick_image_url"] == f"/api/runs/{run.id}/candidates/{pick.id}/image"
    gated = results["items"][1]
    assert gated["run_id"] is None and gated["match_image_url"] is None
    only = (
        await client.get(
            f"/api/taste/evaluations/{row.id}/results",
            headers=headers,
            params={"outcome": "gated", "source": "seed"},
        )
    ).json()
    assert [r["movie_id"] for r in only["items"]] == [other_id]
    listing = (await client.get("/api/taste/evaluations", headers=headers)).json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == row.id
    headline = (await client.get("/api/taste", headers=headers)).json()["evaluation"]
    assert headline["latest"]["id"] == row.id and headline["running"] is None
    assert (await client.get("/api/taste/evaluations/999", headers=headers)).status_code == 404
    assert (
        await client.get("/api/taste/evaluations/999/results", headers=headers)
    ).status_code == 404
    assert str(data_dir) not in json.dumps(results)


# ── Exemplar thumbnails, search, and source ──────────────────────────────


def _picture(width: int, height: int) -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), (30, 120, 200)).save(out, format="PNG")
    return out.getvalue()


async def _exemplar(
    session: AsyncSession, data_dir: Path, title: str, data: bytes, n: int
) -> Exemplar:
    """A seed exemplar of a movie of its own, with its kept image in the store."""
    movie = Movie(
        radarr_id=100 + n,
        title=title,
        sort_title=title.lower(),
        year=2000 + n,
        radarr_path=f"/radarr/movies/{title}",
        has_file=True,
        is_present=True,
        last_seen_at=NOW,
    )
    session.add(movie)
    await session.flush()
    sha = hashlib.sha256(data).hexdigest()
    store = data_dir / "ml" / "exemplars"
    store.mkdir(parents=True, exist_ok=True)
    (store / f"{sha}.png").write_bytes(data)
    row = Exemplar(
        movie_id=movie.id,
        polarity="positive",
        weight=1.0,
        source="seed",
        state="active",
        sha256=sha,
        file_name=f"{sha}.png",
        staged_name=f"{title} ({2000 + n}).png",
    )
    session.add(row)
    await session.commit()
    return row


def _jpeg_size(data: bytes) -> tuple[int, int]:
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "JPEG"
        return image.size


async def test_an_exemplar_thumbnail_is_made_once_kept_and_revalidated(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    original = _picture(500, 750)
    row = await _exemplar(db_session, data_dir, "Heat", original, 1)
    url = f"/api/taste/exemplars/{row.id}/image"

    small = await client.get(url, headers=headers, params={"width": 160})
    assert small.status_code == 200, small.text
    assert small.headers["content-type"] == "image/jpeg"
    assert _jpeg_size(small.content) == (160, 240)
    assert small.headers["etag"] == f'"{row.sha256}-160"'
    kept = data_dir / "cache" / "thumbs" / f"{row.sha256}-160.jpg"
    assert kept.read_bytes() == small.content

    # The second request is served from the cache: the kept image is not read again.
    (data_dir / "ml" / "exemplars" / row.file_name).unlink()
    again = await client.get(url, headers=headers, params={"width": 160})
    assert again.status_code == 200 and again.content == small.content
    unchanged = await client.get(
        url, headers={**headers, "If-None-Match": f'"{row.sha256}-160"'}, params={"width": 160}
    )
    assert unchanged.status_code == 304 and unchanged.content == b""

    # Without a width the route answers as it always did: the kept file, its hash the ETag.
    (data_dir / "ml" / "exemplars" / row.file_name).write_bytes(original)
    whole = await client.get(url, headers=headers)
    assert whole.status_code == 200 and whole.content == original
    assert whole.headers["content-type"] == "image/png"
    assert whole.headers["etag"] == f'"{row.sha256}"'


async def test_exemplar_thumbnail_refusals(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    narrow = await _exemplar(db_session, data_dir, "Moon", _picture(100, 150), 1)
    served = await client.get(
        f"/api/taste/exemplars/{narrow.id}/image", headers=headers, params={"width": 640}
    )
    assert _jpeg_size(served.content) == (100, 150)  # never enlarged

    broken = await _exemplar(db_session, data_dir, "Alien", b"not an image at all", 2)
    url = f"/api/taste/exemplars/{broken.id}/image"
    assert (await client.get(url, headers=headers, params={"width": 500})).status_code == 422
    refused = await client.get(url, headers=headers, params={"width": 320})
    assert refused.status_code == 409
    assert not (data_dir / "cache" / "thumbs" / f"{broken.sha256}-320.jpg").exists()
    # The file itself is still served as it is: only a thumbnail needs it to decode.
    assert (await client.get(url, headers=headers)).content == b"not an image at all"

    (data_dir / "ml" / "exemplars" / narrow.file_name).write_bytes(b"changed")
    changed = await client.get(
        f"/api/taste/exemplars/{narrow.id}/image", headers=headers, params={"width": 320}
    )
    assert changed.status_code == 404
    assert (await client.get(url, params={"width": 320})).status_code == 401


async def test_exemplars_are_searched_by_title(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    for n, title in enumerate(["Alien", "Aliens", "100% Wolf", "Heat", "A_B"], start=1):
        await _exemplar(db_session, data_dir, title, _picture(10, 15 + n), n)

    async def titles(q: str) -> tuple[int, list[str]]:
        found = (await client.get("/api/taste/exemplars", headers=headers, params={"q": q})).json()
        return found["total"], sorted(item["title"] for item in found["items"])

    assert await titles("alien") == (2, ["Alien", "Aliens"])
    assert await titles("ALIENS") == (1, ["Aliens"])
    assert await titles("nothing like it") == (0, [])
    assert await titles("%") == (1, ["100% Wolf"])
    assert await titles("_") == (1, ["A_B"])
    too_long = await client.get("/api/taste/exemplars", headers=headers, params={"q": "x" * 101})
    assert too_long.status_code == 422


async def test_exemplars_are_filtered_by_source(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    ids = await _run(db_session, data_dir)
    await client.post(
        f"/api/runs/{ids['run']}/feedback",
        headers=headers,
        json={"action": "approval", "deploy": False, "idempotency_key": "s"},
    )
    await _exemplar(db_session, data_dir, "Heat", _picture(10, 15), 1)

    async def sources(source: str) -> tuple[int, set[str]]:
        found = (
            await client.get("/api/taste/exemplars", headers=headers, params={"source": source})
        ).json()
        return found["total"], {item["source"] for item in found["items"]}

    assert await sources("feedback") == (1, {"feedback"})
    assert await sources("seed") == (1, {"seed"})
    unknown = await client.get("/api/taste/exemplars", headers=headers, params={"source": "x"})
    assert unknown.status_code == 422


async def test_the_library_marks_exactly_the_movies_the_review_list_holds(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    alpha = await _run(db_session, data_dir, title="Alpha", n=1)
    beta = await _run(db_session, data_dir, title="Beta", n=2)
    gamma = await _run(db_session, data_dir, title="Gamma", n=3)
    answered = await client.post(
        f"/api/runs/{alpha['run']}/feedback",
        headers=headers,
        json={"action": "approval", "idempotency_key": "a", "deploy": False},
    )
    assert answered.status_code == 201
    await enqueue_run(db_session, beta["movie"])

    movies = (await client.get("/api/movies", headers=headers)).json()["items"]
    marked = {item["title"] for item in movies if item["awaiting_review"]}
    listed, _, _ = await _review(client, headers)
    assert marked == set(listed) == {"Gamma"}
    one = await client.get(f"/api/movies/{gamma['movie']}", headers=headers)
    assert one.json()["awaiting_review"] is True
    other = await client.get(f"/api/movies/{beta['movie']}", headers=headers)
    assert other.json()["awaiting_review"] is False


async def test_the_menus_count_leaves_out_a_movie_being_run_again(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    alpha = await _run(db_session, data_dir, title="Alpha", n=1)
    await _run(db_session, data_dir, title="Beta", n=2)
    await enqueue_run(db_session, alpha["movie"])  # Alpha waits for a review and is run again

    status_count = (await client.get("/api/taste", headers=headers)).json()["pending_reviews"]
    listed, _, queued = await _review(client, headers)
    movies = (await client.get("/api/movies", headers=headers)).json()["items"]
    marked = [item["title"] for item in movies if item["awaiting_review"]]
    assert queued == 1
    assert status_count == len(listed) == len(marked) == 1
    assert set(listed) == set(marked) == {"Beta"}


async def test_an_evaluation_records_its_engine_values_and_its_runs_keep_them(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    from marquee.db.models import Evaluation, TextProfileRow
    from marquee.jobs.handlers import poster_run
    from marquee.library import engine_settings, text_profiles

    await _evaluable(db_session, 1)
    await engine_settings.save(db_session, {"engine_min_width": 1000})
    queued = await client.post("/api/taste/evaluations", headers=headers)
    assert queued.status_code == 202
    evaluation_id = queued.json()["evaluation"]["id"]
    row = await db_session.get(Evaluation, evaluation_id)
    recorded = row.engine
    await db_session.commit()
    assert recorded["fields"]["GATE_MIN_WIDTH"] == 1000

    # A save while it runs changes what a run of the product loop gets, not its runs.
    await engine_settings.save(db_session, {"engine_min_width": 2000})
    textless = await db_session.scalar(
        select(TextProfileRow.id).where(TextProfileRow.key == "textless")
    )
    await text_profiles.activate(db_session, textless)
    masked = await poster_run.engine_of(db_session, {"evaluation_id": evaluation_id, "movie_id": 1})
    product = await poster_run.engine_of(db_session, {"movie_id": 1})
    await db_session.commit()
    assert masked == recorded
    assert product["fields"]["GATE_MIN_WIDTH"] == 2000
    assert product["text"]["profile"]["key"] == "textless"
    assert masked["text"]["profile"]["key"] == "title_only"


async def test_learned_correction_off_queues_a_weighted_evaluation(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    from marquee.library import engine_settings

    await _evaluable(db_session, 1)
    await engine_settings.save(db_session, {"engine_learned_correction": "off"})
    queued = await client.post("/api/taste/evaluations", headers=headers)
    assert queued.json()["evaluation"]["scorer"] == "weighted"


async def test_an_evaluation_records_the_scorer_its_runs_will_use(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An active residual ranks only while it is bound to the profile and to the weights in
    effect; with other weights it is dormant and the evaluation is weighted."""
    from types import SimpleNamespace

    from marquee.db.models import Evaluation, ResidualTraining
    from marquee.library import engine_settings
    from marquee.ml.residual import baseline_signature
    from marquee.taste import rebuild, residuals

    await _evaluable(db_session, 1)
    profile = await rebuild.active_profile(db_session)
    weights = (await engine_settings.pipeline(db_session)).scorer_weights
    sha = "e" * 64
    db_session.add(
        ResidualTraining(
            profile_id=profile.id,
            profile_sha256=profile.sha256,
            outcome="activate",
            subjects=30,
            pairs=300,
            events=30,
            evidence_digest="f" * 64,
            report={},
            artifact_sha256=sha,
            file_name=f"{sha}.npz",
            is_active=True,
        )
    )
    await db_session.commit()
    # The artifact as trained: on the weights in effect now.
    monkeypatch.setattr(
        residuals,
        "_load",
        lambda row: SimpleNamespace(
            baseline_signature=baseline_signature(weights), feature_names=[], weights=[]
        ),
    )

    bound = await client.post("/api/taste/evaluations", headers=headers)
    assert bound.json()["evaluation"]["scorer"] == "residual"
    first = await db_session.get(Evaluation, bound.json()["evaluation"]["id"])
    assert first.residual_id is not None
    await db_session.commit()

    # Finish it, change the weights, and queue another: dormant, so weighted.
    from sqlalchemy import update

    from marquee.db.models import Job

    await db_session.execute(update(Job).values(state="succeeded"))
    changed = {**engine_settings.defaults()["engine_weights"], "knn_sim": 0.3}
    await engine_settings.save(db_session, {"engine_weights": changed})
    dormant = await client.post("/api/taste/evaluations", headers=headers)
    assert dormant.status_code == 202
    second = dormant.json()["evaluation"]
    assert second["scorer"] == "weighted"
    row = await db_session.get(Evaluation, second["id"])
    await db_session.refresh(row)
    assert row.residual_id is None
    state = await residuals.state(db_session)
    assert state["in_use"] is False and "Ranking weights changed since training" in state["why"]
    assert await residuals.ranking(db_session) is None


async def test_review_queue_includes_top_six_design_image_urls_and_exemplars_filter_by_movie_ids(
    client: AsyncClient, db_session: AsyncSession, headers: dict, data_dir: Path
) -> None:
    from marquee.db.models import Exemplar, RunCandidate

    alpha = await _run(db_session, data_dir, title="Alpha", n=1)
    beta = await _run(db_session, data_dir, title="Beta", n=2)
    # Add 7 distinct designs on Alpha's run (including a second variant in stack 1).
    extra = [
        RunCandidate(
            run_id=alpha["run"],
            source_file="stack1_b.jpg",
            sha256="1" * 64,
            rank=2,
            stack_rank=1,
            stack_label="B",
            is_pick=False,
        ),
        *[
            RunCandidate(
                run_id=alpha["run"],
                source_file=f"design_{k}.jpg",
                sha256=f"{k}" * 64,
                rank=k + 1,
                stack_rank=k,
                stack_label="A",
                is_pick=False,
            )
            for k in range(3, 9)
        ],
    ]
    db_session.add_all(extra)
    await db_session.commit()

    listed = (await client.get("/api/review", headers=headers)).json()["items"]
    alpha_item = next(item for item in listed if item["movie_id"] == alpha["movie"])
    assert len(alpha_item["design_image_urls"]) == 6
    assert alpha_item["design_image_urls"][0] == alpha_item["pick_image_url"]
    assert alpha_item["designs"] == 10

    # Batch exemplar query by movie_ids.
    db_session.add_all(
        [
            Exemplar(
                movie_id=alpha["movie"],
                polarity="positive",
                weight=1.0,
                source="seed",
                state="active",
                sha256="a" * 64,
                file_name=f"{'a' * 64}.png",
                staged_name="Alpha (2000).png",
            ),
            Exemplar(
                movie_id=beta["movie"],
                polarity="positive",
                weight=1.0,
                source="seed",
                state="active",
                sha256="b" * 64,
                file_name=f"{'b' * 64}.png",
                staged_name="Beta (2001).png",
            ),
        ]
    )
    await db_session.commit()
    fetched = await client.get(
        "/api/taste/exemplars",
        headers=headers,
        params=[("movie_ids", alpha["movie"]), ("movie_ids", beta["movie"])],
    )
    assert fetched.status_code == 200
    assert {item["movie_id"] for item in fetched.json()["items"]} == {
        alpha["movie"],
        beta["movie"],
    }


async def test_an_unranked_run_in_the_review_queue_is_used_or_dismissed(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    data_dir: Path,
    registered_profile: None,
    unranked_run: Callable[..., Any],
) -> None:
    ranked = await _run(db_session, data_dir, title="Alpha", n=1)
    beta = await _run(db_session, data_dir, title="Beta", n=2)
    ids = await unranked_run(db_session, beta["movie"])
    url = f"/api/runs/{ids['run']}"

    items = {
        i["title"]: i for i in (await client.get("/api/review", headers=headers)).json()["items"]
    }
    item = items["Beta"]
    assert (item["run_id"], item["run_type"]) == (ids["run"], "unranked")
    assert (item["designs"], item["posters"], item["ranked"]) == (2, 3, None)
    assert item["pick_image_url"] is None and item["blind"] is None
    assert item["design_image_urls"] == [
        f"{url}/candidates/{ids[name]}/image" for name in ("one-a.jpg", "fanart-7.jpg")
    ]
    assert (items["Alpha"]["run_type"], items["Alpha"]["posters"]) == ("ranked", None)

    async def answer(run: int, key: str, **body: Any) -> Any:
        return await client.post(
            f"/api/runs/{run}/feedback",
            headers=headers,
            json={"idempotency_key": key, "deploy": False, **body},
        )

    refused = await answer(ids["run"], "a", action="approval")
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Answer: Not available for an unranked run",
    )
    refused = await answer(ranked["run"], "b", action="dismiss")
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Answer: Only available for an unranked run",
    )

    for key, body, taught, answers in (
        ("c", {"action": "select", "candidate_id": ids["one-b.jpg"]}, ["one-b.jpg"], 1),
        ("d", {"action": "dismiss"}, [], 2),
    ):
        made = await answer(ids["run"], key, **body)
        assert made.status_code == 201, made.text
        result = made.json()
        assert [e["source_file"] for e in result["exemplars"]["created"]] == taught
        assert (result["exemplars"]["ended"], result["exemplars"]["reactivated"]) == ([], [])
        assert (result["jobs"]["rebuild"] is not None) == bool(taught)
        listed, _, _ = await _review(client, headers)
        assert set(listed) == {"Alpha"}
        of_run = (await client.get(f"{url}/feedback", headers=headers)).json()["items"]
        assert body["action"] in {event["action"] for event in of_run}
        # The select and, after it, its undo are listed; the dismiss is not.
        of_taste = (await client.get("/api/feedback", headers=headers)).json()
        assert of_taste["total"] == answers
        assert "dismiss" not in {event["action"] for event in of_taste["items"]}
        undone = await client.post(f"/api/feedback/{result['event']['id']}/revoke", headers=headers)
        assert undone.status_code == 201, undone.text
        listed, _, _ = await _review(client, headers)
        assert set(listed) == {"Alpha", "Beta"}
    status = (await client.get("/api/taste", headers=headers)).json()
    assert status["agreement"]["blind"]["reviewed"] == 0 and status["pending_reviews"] == 2
