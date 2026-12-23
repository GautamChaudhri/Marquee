"""The run and deployment routes against the test database."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.artwork import large, runs
from marquee.config import settings
from marquee.db.models import Artwork, Deployment, Job, Movie, PosterRun, RunCandidate

NOW = datetime(2026, 11, 24, tzinfo=UTC)
RADARR_ROOT = "/radarr/movies"

ROUTES = [
    ("POST", "/api/movies/1/run"),
    ("POST", "/api/runs/batch"),
    ("GET", "/api/runs/batch/preview?scope=needs-poster"),
    ("GET", "/api/runs"),
    ("GET", "/api/runs/1"),
    ("GET", "/api/runs/1/candidates/1/image"),
    ("GET", "/api/runs/1/candidates/1/image/large"),
    ("GET", "/api/runs/1/candidates/1/evidence"),
    ("POST", "/api/runs/1/candidates/1/large"),
    ("POST", "/api/runs/1/deploy"),
    ("GET", "/api/deployments"),
    ("POST", "/api/deployments/1/restore"),
]


@pytest.fixture
def headers(api_key: str) -> dict[str, str]:
    return {"X-Api-Key": api_key}


@pytest.fixture
def runs_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    settings.runs_dir.mkdir(parents=True)
    return settings.runs_dir


def _movie(radarr_id: int, title: str, **values: object) -> Movie:
    defaults: dict[str, object] = {
        "radarr_id": radarr_id,
        "title": title,
        "sort_title": title.lower(),
        "radarr_path": f"{RADARR_ROOT}/{title}",
        "has_file": True,
        "is_present": True,
        "tmdb_id": 100 + radarr_id,
        "tmdb_enriched_at": NOW,
        "last_seen_at": NOW,
    }
    return Movie(**{**defaults, **values})


async def _run(session: AsyncSession, runs_dir: Path) -> dict[str, int]:
    """A movie and a completed run: the pick (downloaded), another, and one never downloaded."""
    movie = _movie(1, "Alpha")
    session.add(movie)
    await session.flush()
    run = PosterRun(
        movie_id=movie.id,
        state="completed",
        run_folder="00000001-alpha",
        started_at=NOW,
        counts={"ranked": 2},
        engine_status="completed",
    )
    session.add(run)
    await session.flush()
    folder = runs_dir / run.run_folder
    folder.mkdir()
    (folder / "pick.jpg").write_bytes(b"\xff\xd8pick")
    (folder / "other.png").write_bytes(b"other")
    pick = RunCandidate(
        run_id=run.id,
        source_file="pick.jpg",
        sha256=hashlib.sha256(b"\xff\xd8pick").hexdigest(),
        rank=1,
        final_score=0.9,
        stack_rank=1,
        stack_label="A",
        is_pick=True,
    )
    other = RunCandidate(
        run_id=run.id,
        source_file="other.png",
        sha256=hashlib.sha256(b"other").hexdigest(),
        rank=2,
        final_score=0.5,
        stack_rank=2,
        stack_label="A",
    )
    never = RunCandidate(run_id=run.id, source_file="never.jpg", rejection_reason="resolution")
    session.add_all([pick, other, never])
    await session.commit()
    return {"movie": movie.id, "run": run.id, "pick": pick.id, "other": other.id, "never": never.id}


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_every_run_route_needs_the_key(
    offline_client: AsyncClient, method: str, path: str
) -> None:
    assert (await offline_client.request(method, path)).status_code == 401
    wrong = await offline_client.request(method, path, headers={"X-Api-Key": "wrong"})
    assert wrong.status_code == 401


async def test_a_run_is_queued_once_per_movie(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    movie = _movie(1, "Alpha")
    wanted = _movie(2, "Bravo", has_file=False)
    db_session.add_all([movie, wanted])
    await db_session.commit()

    first = await client.post(f"/api/movies/{movie.id}/run", headers=headers)
    again = await client.post(f"/api/movies/{movie.id}/run", headers=headers)

    assert first.status_code == 202 and again.status_code == 200
    assert first.json()["id"] == again.json()["id"]
    assert first.json()["kind"] == "poster_run"
    assert first.json()["payload"] == {"movie_id": movie.id}
    refused = await client.post(f"/api/movies/{wanted.id}/run", headers=headers)
    assert refused.status_code == 409 and "has no movie file" in refused.json()["detail"]
    assert (await client.post("/api/movies/999/run", headers=headers)).status_code == 404


async def test_batches_by_scope_or_by_movie(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    alpha, bravo, delta = _movie(1, "Alpha"), _movie(2, "Bravo"), _movie(4, "Delta")
    unready = _movie(3, "Charlie", tmdb_enriched_at=None)
    db_session.add_all([alpha, bravo, delta, unready])
    await db_session.commit()

    by_scope = await client.post(
        "/api/runs/batch", headers=headers, json={"scope": "all", "limit": 1}
    )
    assert by_scope.status_code == 202
    body = by_scope.json()
    assert (body["movies"], body["queued"], body["batch"]["kind"]) == (1, 1, "batch")

    by_ids = await client.post(
        "/api/runs/batch", headers=headers, json={"movie_ids": [alpha.id, bravo.id]}
    )
    # Alpha's run from the scope batch is still queued, so it is left out.
    assert (by_ids.json()["movies"], by_ids.json()["queued"]) == (2, 1)
    # The Library page's own selection is not a rerun; the Review page says when it is one.
    assert by_ids.json()["batch"]["payload"] == {"movies": 2}
    rerun = await client.post(
        "/api/runs/batch", headers=headers, json={"movie_ids": [delta.id], "rerun": True}
    )
    assert rerun.json()["batch"]["payload"] == {"movies": 1, "rerun": True}

    # Every movie named has a run queued already: an ordinary answer with nothing queued.
    again = await client.post(
        "/api/runs/batch", headers=headers, json={"movie_ids": [alpha.id, bravo.id]}
    )
    assert again.status_code == 202, again.text
    body = again.json()
    assert (body["movies"], body["queued"], body["batch"]["state"]) == (2, 0, "succeeded")
    assert body["batch"]["finished_at"] is not None
    # A scope that covers no movie answers the same way.
    nothing = await client.post(
        "/api/runs/batch", headers=headers, json={"scope": "needs-poster", "limit": 5}
    )
    assert nothing.status_code == 202, nothing.text

    refused = await client.post(
        "/api/runs/batch", headers=headers, json={"movie_ids": [bravo.id, unready.id, 999]}
    )
    assert refused.status_code == 422
    assert refused.json()["detail"] == "Movies that cannot be run: 2"
    for bad in (
        {},
        {"scope": "all", "movie_ids": [1]},
        {"movie_ids": [1], "limit": 2},
        {"scope": "x"},
    ):
        assert (await client.post("/api/runs/batch", headers=headers, json=bad)).status_code == 422


@pytest.mark.taste_profile_gate
async def test_no_run_is_queued_without_a_taste_profile(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marquee.config import pipeline_settings

    profile = tmp_path / "profile.npz"
    monkeypatch.setattr(pipeline_settings, "TASTE_PROFILE_PATH", profile)
    movie = _movie(1, "Alpha")
    failed = Job(kind="poster_run", job_class="gpu", state="failed", payload={"movie_id": 1})
    other = Job(kind="library_sync", job_class="network", state="failed", payload={})
    db_session.add_all([movie, failed, other])
    await db_session.commit()
    before = await db_session.scalar(select(func.count()).select_from(Job))
    refusal = {
        "detail": "No taste profile exists, and a run needs one. Build it on the Taste page.",
        "code": "no_taste_profile",
    }
    for path, body in [
        (f"/api/movies/{movie.id}/run", None),
        ("/api/runs/batch", {"scope": "needs-poster"}),
        ("/api/runs/batch", {"movie_ids": [movie.id]}),
        (f"/api/jobs/{failed.id}/retry", None),
        ("/api/taste/evaluations", {}),
    ]:
        refused = await client.post(path, headers=headers, json=body)
        assert (refused.status_code, refused.json()) == (409, refusal), path
    assert await db_session.scalar(select(func.count()).select_from(Job)) == before
    assert (await client.get("/api/taste", headers=headers)).json()["profile_ready"] is False
    # Only a run needs the profile.
    assert (await client.post(f"/api/jobs/{other.id}/retry", headers=headers)).status_code == 200

    profile.write_bytes(b"a profile")
    assert (await client.get("/api/taste", headers=headers)).json()["profile_ready"] is True
    queued = await client.post(f"/api/movies/{movie.id}/run", headers=headers)
    assert queued.status_code == 202


async def test_runs_list_and_detail(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)

    listing = (
        await client.get("/api/runs", headers=headers, params={"movie_id": ids["movie"]})
    ).json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == ids["run"]
    assert (await client.get("/api/runs", headers=headers, params={"state": "failed"})).json()[
        "total"
    ] == 0
    assert (
        await client.get("/api/runs", headers=headers, params={"state": "lost"})
    ).status_code == 422

    detail = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()
    assert [c["source_file"] for c in detail["candidates"]] == [
        "pick.jpg",
        "other.png",
        "never.jpg",
    ]
    pick, _, never = detail["candidates"]
    assert (pick["stack"], pick["is_pick"], pick["rank"]) == ("1A", True, 1)
    assert pick["image_url"] == f"/api/runs/{ids['run']}/candidates/{ids['pick']}/image"
    assert never["image_url"] is None and never["sha256"] is None
    # This run's folder holds no archive and no large copies.
    assert detail["text_profile"] is None
    assert all(c["score_parts"] is None for c in detail["candidates"])
    assert all(c["large_image_url"] is None for c in detail["candidates"])
    assert detail["run_folder"] == "00000001-alpha"
    assert str(runs_dir) not in str(detail) and RADARR_ROOT not in str(detail)
    assert (await client.get("/api/runs/999", headers=headers)).status_code == 404


async def test_a_candidate_image_is_served_from_its_run_folder(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    base = f"/api/runs/{ids['run']}/candidates"

    image = await client.get(f"{base}/{ids['pick']}/image", headers=headers)
    assert image.status_code == 200 and image.content == b"\xff\xd8pick"
    assert image.headers["content-type"] == "image/jpeg"
    etag = image.headers["etag"]
    assert etag == f'"{hashlib.sha256(b"\xff\xd8pick").hexdigest()}"'
    cached = await client.get(
        f"{base}/{ids['pick']}/image", headers={**headers, "If-None-Match": etag}
    )
    assert cached.status_code == 304
    assert (await client.get(f"{base}/{ids['other']}/image", headers=headers)).headers[
        "content-type"
    ] == "image/png"

    assert (await client.get(f"{base}/{ids['never']}/image", headers=headers)).status_code == 404
    assert (
        await client.get(f"/api/runs/999/candidates/{ids['pick']}/image", headers=headers)
    ).status_code == 404
    (runs_dir / "00000001-alpha" / "pick.jpg").write_bytes(b"changed")
    assert (await client.get(f"{base}/{ids['pick']}/image", headers=headers)).status_code == 404


async def test_a_run_says_what_each_ranked_score_is_made_of(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    rows = [
        {
            "orig_filename": "pick.jpg",
            "rank": 1,
            "contributions": {"knn_sim": 0.6, "aesthetic": 0.3},
            "normalized_features": {"knn_sim": 1.0, "aesthetic": 0.75},
        },
        {"orig_filename": "other.png", "rank": 2, "contributions": {"knn_sim": 0.5}},
        # Not ranked in the record, so its parts are not given whatever the archive says.
        {"orig_filename": "never.jpg", "rank": 3, "contributions": {"knn_sim": 0.1}},
    ]
    (runs_dir / "00000001-alpha" / "pipeline_run.json").write_text(
        json.dumps({"diagnostic_ledger": {"candidates": rows}})
    )

    detail = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()

    # No row reached the reader, so the record names no text profile.
    assert detail["text_profile"] is None
    pick, other, never = detail["candidates"]
    assert pick["score_parts"] == [
        {"feature": "knn_sim", "contribution": 0.6, "value": 1.0},
        {"feature": "aesthetic", "contribution": 0.3, "value": 0.75},
    ]
    assert other["score_parts"] == [{"feature": "knn_sim", "contribution": 0.5, "value": None}]
    assert never["score_parts"] is None


async def test_candidates_carry_their_group_and_the_run_its_sections(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    db_session.add_all(
        [
            RunCandidate(run_id=ids["run"], source_file=name, rejection_reason=reason)
            for name, reason in (
                ("t1.jpg", "text_heavy"),
                ("t2.jpg", "text_heavy"),
                ("d1.jpg", "dedup_sha256"),
                ("e1.jpg", "download_error: timed out"),
            )
        ]
    )
    await db_session.commit()
    # The run's folder holds no archive: the groups come from the rows alone.
    detail = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()

    by_file = {c["source_file"]: (c["group"], c["reason"]) for c in detail["candidates"]}
    assert by_file == {
        "pick.jpg": ("ranked", None),
        "other.png": ("ranked", None),
        "never.jpg": ("other", "resolution"),
        "t1.jpg": ("other_text", "Excess text"),
        "t2.jpg": ("other_text", "Excess text"),
        "d1.jpg": ("duplicate", "Same file"),
        "e1.jpg": ("not_processed", "Download failed"),
    }
    assert [(g["key"], g["label"], g["count"]) for g in detail["groups"]] == [
        ("duplicate", "Duplicate", 1),
        ("other_text", "Excess text", 2),
        ("not_processed", "Processing failed", 1),
        ("other", "Other", 1),
    ]


def _png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (40, 40, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


async def test_a_candidates_evidence_comes_from_its_runs_record(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    folder = runs_dir / "00000001-alpha"
    (folder / "other.png").write_bytes(_png(50, 75))
    removed = RunCandidate(
        run_id=ids["run"],
        source_file="removed.png",
        sha256="f" * 64,
        rejection_reason="text_heavy",
    )
    twin = RunCandidate(run_id=ids["run"], source_file="twin.png", rejection_reason="dedup_sha256")
    db_session.add_all([removed, twin])
    await db_session.commit()
    (folder / "removed.png").write_bytes(_png(40, 60))
    box = [[1.0, 2.0], [30.0, 2.0], [30.0, 9.0], [1.0, 9.0]]
    payload = {
        "title": "Alpha",
        "media_type": "movie",
        "config": {"ocr": {"max_residual_boxes": 0, "document_preprocessor": False}},
        "diagnostic_ledger": {
            "candidates": [
                {
                    "orig_filename": "removed.png",
                    "image_path": str(folder / "2-ocr-rejected" / "text_heavy__removed.png"),
                    "rejection_reason": "text_heavy",
                    "ocr_detected_text": "quill credits",
                    "ocr_title_bbox": box,
                    "ocr_residual_boxes": [
                        {"text": "credits", "confidence": 0.9, "bbox": box, "geometry_valid": True}
                    ],
                    "ocr_display_regions": [
                        {
                            "text": "credits",
                            "confidence": 0.9,
                            "category": "billing",
                            "counts_toward_rejection": True,
                        }
                    ],
                    "ocr_text_profile": {"id": "title_only", "name": "Title Only"},
                },
                {
                    "orig_filename": "twin.png",
                    "rejection_reason": "dedup_sha256",
                    "dedup_kept": "pick.jpg",
                },
                {"orig_filename": "other.png", "rank": 2, "final_score": 0.5},
                {
                    "orig_filename": "untitled.png",
                    "rejection_reason": "no_title",
                    "ocr_detected_text": "credits",
                    "ocr_display_regions": [
                        {"text": "credits", "confidence": 0.9, "counts_toward_rejection": False}
                    ],
                },
            ]
        },
    }
    (folder / "pipeline_run.json").write_text(json.dumps(payload))
    base = f"/api/runs/{ids['run']}/candidates"

    # The run's text profile comes from its record, once for the run; a built-in recorded as
    # "Title Only" is named as it is now.
    run_body = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()
    assert run_body["text_profile"] == "Title only"

    answer = await client.get(f"{base}/{removed.id}/evidence", headers=headers)
    assert answer.status_code == 200
    body = answer.json()
    assert (body["candidate_id"], body["group"], body["heading"], body["reason"]) == (
        removed.id,
        "other_text",
        "Excess text",
        "Excess text",
    )
    assert body["sentence"] == "More text than the profile allows."
    assert body["frame"] == {"width": 40, "height": 60}
    assert body["drawable"] is True
    assert body["regions"] == [
        {
            "text": "credits",
            "confidence": 0.9,
            "kind": "Billing",
            "counted": True,
            "note": None,
            "polygon": box,
        }
    ]
    assert body["title_area"] == box
    # The counts sum up the text read, under it; they are not lines of their own.
    assert body["lines"] == []
    assert body["text_summary"] == [
        {"label": "Counted", "value": "1"},
        {"label": "Allowed", "value": "0"},
    ]
    # No local path or folder name, and not the record's image_path.
    assert str(runs_dir) not in answer.text and "00000001-alpha" not in answer.text
    assert "2-ocr-rejected" not in answer.text

    twin_body = (await client.get(f"{base}/{twin.id}/evidence", headers=headers)).json()
    assert (twin_body["group"], twin_body["same_as"], twin_body["frame"]) == (
        "duplicate",
        ids["pick"],
        None,
    )
    ranked = (await client.get(f"{base}/{ids['other']}/evidence", headers=headers)).json()
    assert (ranked["group"], ranked["reason"], ranked["frame"]) == (
        "ranked",
        None,
        {"width": 50, "height": 75},
    )
    # No title found: the title the run looked for, from its record; no count on a region.
    untitled = RunCandidate(
        run_id=ids["run"], source_file="untitled.png", rejection_reason="no_title"
    )
    db_session.add(untitled)
    await db_session.commit()
    untitled_body = (await client.get(f"{base}/{untitled.id}/evidence", headers=headers)).json()
    assert {"label": "Expected title", "value": "Alpha"} in untitled_body["lines"]
    assert [(r["counted"], r["note"]) for r in untitled_body["regions"]] == [(None, None)]

    # In the database but not in the record.
    never = (await client.get(f"{base}/{ids['never']}/evidence", headers=headers)).json()
    assert never["sentence"] is None and never["missing"]


async def test_evidence_404s_and_a_damaged_record(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    other_movie = _movie(2, "Bravo")
    db_session.add(other_movie)
    await db_session.flush()
    other_run = PosterRun(
        movie_id=other_movie.id, state="completed", run_folder="00000002-bravo", started_at=NOW
    )
    db_session.add(other_run)
    await db_session.flush()
    stranger = RunCandidate(run_id=other_run.id, source_file="s.jpg", rank=1)
    db_session.add(stranger)
    await db_session.commit()
    base = f"/api/runs/{ids['run']}/candidates"

    assert (
        await client.get(f"/api/runs/999/candidates/{ids['pick']}/evidence", headers=headers)
    ).status_code == 404
    assert (await client.get(f"{base}/999999/evidence", headers=headers)).status_code == 404
    assert (await client.get(f"{base}/{stranger.id}/evidence", headers=headers)).status_code == 404

    # No archive at all, then a damaged one: the row's own group and reason, never a 500.
    gone = await client.get(f"{base}/{ids['never']}/evidence", headers=headers)
    assert gone.status_code == 200
    assert (gone.json()["group"], gone.json()["reason"]) == ("other", "resolution")
    assert gone.json()["missing"] == ["Run record unreadable"]
    for damage in (b"{not json", b'{"diagnostic_ledger": 5}', b"[]", b"\xff\xfe"):
        (runs_dir / "00000001-alpha" / "pipeline_run.json").write_bytes(damage)
        answer = await client.get(f"{base}/{ids['pick']}/evidence", headers=headers)
        assert answer.status_code == 200, damage
        assert (answer.json()["group"], answer.json()["sentence"]) == ("ranked", None)
    # The pick's file is not a picture: no frame, still an answer.
    assert answer.json()["frame"] is None


async def test_a_large_copy_is_served_when_the_run_kept_one(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path, tmp_path: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    base = f"/api/runs/{ids['run']}/candidates"
    folder = runs_dir / "00000001-alpha" / "large"
    folder.mkdir()
    (folder / "pick.jpg").write_bytes(b"\xff\xd8large pick")

    detail = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()
    pick, other, never = detail["candidates"]
    assert pick["large_image_url"] == f"{base}/{ids['pick']}/image/large"
    assert other["large_image_url"] is None and never["large_image_url"] is None

    image = await client.get(pick["large_image_url"], headers=headers)
    assert image.status_code == 200 and image.content == b"\xff\xd8large pick"
    assert image.headers["content-type"] == "image/jpeg"
    cached = await client.get(
        pick["large_image_url"], headers={**headers, "If-None-Match": image.headers["etag"]}
    )
    assert cached.status_code == 304

    assert (
        await client.get(f"{base}/{ids['other']}/image/large", headers=headers)
    ).status_code == 404
    assert (await client.get(f"{base}/999/image/large", headers=headers)).status_code == 404
    assert (
        await client.get(f"/api/runs/999/candidates/{ids['pick']}/image/large", headers=headers)
    ).status_code == 404

    # A copy that is a link out of the runs directory is neither offered nor served.
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"\xff\xd8outside")
    (folder / "pick.jpg").unlink()
    (folder / "pick.jpg").symlink_to(outside)
    detail = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()
    assert detail["candidates"][0]["large_image_url"] is None
    assert (
        await client.get(f"{base}/{ids['pick']}/image/large", headers=headers)
    ).status_code == 404


async def test_a_run_answers_the_same_without_its_stage_folders_and_large_copies(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    """What the run job and retention delete inside a run's folder is read by no route:
    without the stage folders every body is the same, and without ``large/`` only the
    large copy's address goes."""
    ids = await _run(db_session, runs_dir)
    folder = runs_dir / "00000001-alpha"
    for stage in runs.STAGE_FOLDERS:
        (folder / stage).mkdir()
        (folder / stage / "pick.jpg").write_bytes(b"a copy")
    (folder / "large").mkdir()
    (folder / "large" / "pick.jpg").write_bytes(b"\xff\xd8large pick")
    base = f"/api/runs/{ids['run']}"
    names = ("pick", "other", "never")

    async def bodies() -> tuple[dict, list[dict], list[int]]:
        detail = (await client.get(base, headers=headers)).json()
        evidence = [
            (await client.get(f"{base}/candidates/{ids[n]}/evidence", headers=headers)).json()
            for n in names
        ]
        images = [
            (await client.get(f"{base}/candidates/{ids[n]}/image", headers=headers)).status_code
            for n in names
        ]
        return detail, evidence, images

    before = await bodies()
    assert before[0]["candidates"][0]["large_image_url"] is not None

    assert runs.remove_stage_folders(folder.name, runs_dir) == list(runs.STAGE_FOLDERS)
    assert await bodies() == before

    shutil.rmtree(folder / "large")
    detail, evidence, images = await bodies()
    assert (evidence, images) == before[1:]
    assert all(c["large_image_url"] is None for c in detail["candidates"])
    for candidate in before[0]["candidates"]:
        candidate["large_image_url"] = None
    assert detail == before[0]


async def test_a_candidate_image_outside_the_runs_directory_is_refused(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path, tmp_path: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"\xff\xd8pick")
    target = runs_dir / "00000001-alpha" / "pick.jpg"
    target.unlink()
    target.symlink_to(outside)
    response = await client.get(
        f"/api/runs/{ids['run']}/candidates/{ids['pick']}/image", headers=headers
    )
    assert response.status_code == 404


async def test_deploy_queues_the_owners_write(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)

    pick = await client.post(f"/api/runs/{ids['run']}/deploy", headers=headers)
    assert pick.status_code == 202
    assert pick.json()["payload"] == {
        "candidate_id": ids["pick"],
        "initiated_by": "owner",
        "movie_id": ids["movie"],
    }
    # The same request again, while it is the movie's newest write and queued: that job.
    again = await client.post(f"/api/runs/{ids['run']}/deploy", headers=headers)
    assert again.status_code == 200 and again.json()["id"] == pick.json()["id"]
    # Another candidate is a new request: queued, and it wins over the first.
    other = await client.post(
        f"/api/runs/{ids['run']}/deploy", headers=headers, json={"candidate_id": ids["other"]}
    )
    assert other.status_code == 202 and other.json()["id"] > pick.json()["id"]

    # Let the queued deploy finish, so the next request is checked rather than deduplicated.
    await db_session.execute(
        Job.__table__.update().where(Job.kind == "poster_deploy").values(state="succeeded")
    )
    await db_session.commit()
    never = await client.post(
        f"/api/runs/{ids['run']}/deploy", headers=headers, json={"candidate_id": ids["never"]}
    )
    assert never.status_code == 409 and "File not downloaded" in never.json()["detail"]
    stranger = await client.post(
        f"/api/runs/{ids['run']}/deploy", headers=headers, json={"candidate_id": 999}
    )
    assert stranger.status_code == 404
    assert (await client.post("/api/runs/999/deploy", headers=headers)).status_code == 404


async def test_deployments_list_and_restore(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    sha = "c" * 64
    first = Deployment(
        movie_id=ids["movie"],
        artwork_kind="poster",
        action="deploy",
        initiated_by="owner",
        run_id=ids["run"],
        candidate_id=ids["pick"],
        source_file="pick.jpg",
        file_name="poster.jpg",
        new_sha256=sha,
        new_size_bytes=4,
    )
    db_session.add(first)
    await db_session.flush()
    second = Deployment(
        movie_id=ids["movie"],
        artwork_kind="poster",
        action="restore",
        initiated_by="owner",
        file_name="poster.jpg",
        previous_sha256=sha,
        previous_origin="marquee",
        backup_file=f"posters/{ids['movie']}/{sha}.jpg",
        restores_deployment_id=first.id,
    )
    db_session.add(second)
    await db_session.flush()
    third = Deployment(
        movie_id=ids["movie"],
        artwork_kind="poster",
        action="recover",
        initiated_by="policy",
        run_id=ids["run"],
        candidate_id=ids["pick"],
        source_file="mediux-pick.jpg",
        provider="mediux",
        provider_ref="asset-9",
        provider_meta={"creator_username": "sexten"},
        file_name="poster.jpg",
        new_sha256=sha,
        new_size_bytes=4,
    )
    db_session.add(third)
    await db_session.commit()

    listing = (await client.get("/api/deployments", headers=headers)).json()
    assert [d["id"] for d in listing["items"]] == [third.id, second.id, first.id]
    assert (
        listing["items"][0]["action"],
        listing["items"][0]["initiated_by"],
        listing["items"][0]["provider"],
        listing["items"][0]["creator"],
        listing["items"][0]["backup_image_url"],
    ) == ("recover", "policy", "mediux", "sexten", None)
    assert listing["items"][1]["backup_file"] == f"posters/{ids['movie']}/{sha}.jpg"
    assert (await client.get("/api/deployments", headers=headers, params={"movie_id": 999})).json()[
        "total"
    ] == 0

    # Any deployment can be restored, not only the newest (including a recover deployment).
    old = await client.post(f"/api/deployments/{first.id}/restore", headers=headers)
    assert old.status_code == 202
    assert old.json()["kind"] == "poster_restore"
    assert old.json()["payload"] == {"deployment_id": first.id, "movie_id": ids["movie"]}
    # The same restore again is that job; a restore of another deployment is queued too.
    same = await client.post(f"/api/deployments/{first.id}/restore", headers=headers)
    assert same.status_code == 200 and same.json()["id"] == old.json()["id"]
    newest = await client.post(f"/api/deployments/{second.id}/restore", headers=headers)
    assert newest.status_code == 202
    assert newest.json()["id"] > old.json()["id"]
    recovered = await client.post(f"/api/deployments/{third.id}/restore", headers=headers)
    assert recovered.status_code == 202
    assert recovered.json()["payload"] == {"deployment_id": third.id, "movie_id": ids["movie"]}
    assert (await client.post("/api/deployments/999/restore", headers=headers)).status_code == 404


async def test_movie_items_carry_their_poster_origin_and_latest_run(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    body = (await client.get(f"/api/movies/{ids['movie']}", headers=headers)).json()
    assert (body["poster_origin"], body["latest_run_id"]) == (None, ids["run"])
    listing = (await client.get("/api/movies", headers=headers)).json()
    assert listing["items"][0]["latest_run_id"] == ids["run"]
    assert (await db_session.scalar(select(PosterRun.id))) == ids["run"]


async def test_a_masked_run_is_listed_when_asked_read_only_and_never_deployed_from(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    run = await db_session.get(PosterRun, ids["run"])
    assert run is not None
    run.masked = True
    await db_session.commit()

    def listed(params: dict) -> list[int]:
        return [item["id"] for item in params["items"]]

    default = (await client.get("/api/runs", headers=headers)).json()
    assert default["total"] == 0
    masked = (await client.get("/api/runs", headers=headers, params={"masked": "true"})).json()
    assert listed(masked) == [ids["run"]] and masked["items"][0]["masked"] is True
    anything = (await client.get("/api/runs", headers=headers, params={"masked": "any"})).json()
    assert listed(anything) == [ids["run"]]
    assert (
        await client.get("/api/runs", headers=headers, params={"masked": "maybe"})
    ).status_code == 422

    detail = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()
    assert detail["masked"] is True and detail["blind"] is True
    assert detail["residual_id"] is None
    image = await client.get(
        f"/api/runs/{ids['run']}/candidates/{ids['pick']}/image", headers=headers
    )
    assert image.status_code == 200

    deploy = await client.post(f"/api/runs/{ids['run']}/deploy", headers=headers)
    assert deploy.status_code == 409 and "is a blind run" in deploy.json()["detail"]
    answer = await client.post(
        f"/api/runs/{ids['run']}/feedback",
        headers=headers,
        json={"action": "approval", "idempotency_key": "masked-1", "deploy": False},
    )
    assert answer.status_code == 409 and "is a blind run" in answer.json()["detail"]


# ── The needs-poster scope ────────────────────────────────────────────────

NEEDS_POSTER_STATES = ("none", "waiting", "answered", "revoked", "being_run", "masked")
"""Review states; a movie needs a poster when it has none, is eligible, and is in one of
none, answered, or masked (a masked run is not the product loop's)."""


async def _scoped_movie(
    session: AsyncSession, n: int, state: str, *, poster: bool, eligible: bool
) -> int:
    from marquee.db.models import Artwork, PreferenceEvent
    from marquee.jobs.handlers.poster_run import enqueue_run

    movie = _movie(n, f"Movie {n:03d}", **({} if eligible else {"tmdb_enriched_at": None}))
    session.add(movie)
    await session.flush()
    if poster:
        session.add(
            Artwork(
                movie_id=movie.id,
                artwork_kind="poster",
                file_name="poster.jpg",
                sha256=f"{n:064x}",
                size_bytes=1,
                file_modified_at=NOW,
                origin="library",
                first_seen_at=NOW,
                last_seen_at=NOW,
            )
        )
    if state != "none":
        run = PosterRun(
            movie_id=movie.id,
            state="completed",
            run_folder=f"run-{n}",
            started_at=NOW,
            finished_at=NOW,
            masked=state == "masked",
        )
        session.add(run)
        await session.flush()
        if state in ("answered", "revoked"):
            answer = PreferenceEvent(
                movie_id=movie.id,
                run_id=run.id,
                action="approval",
                exposed=[],
                context={},
                idempotency_key=f"answer-{n}",
            )
            session.add(answer)
            await session.flush()
            if state == "revoked":
                session.add(
                    PreferenceEvent(
                        movie_id=movie.id,
                        run_id=run.id,
                        action="revoke",
                        exposed=[],
                        context={},
                        revokes_event_id=answer.id,
                        idempotency_key=f"revoke-{n}",
                    )
                )
    await session.commit()
    if state == "being_run":
        await enqueue_run(session, movie.id)
    return movie.id


async def test_needs_poster_covers_eligible_movies_with_no_poster_and_nothing_to_review(
    client: AsyncClient, db_session: AsyncSession, headers: dict
) -> None:
    expected: list[int] = []
    n = 0
    for state in NEEDS_POSTER_STATES:
        for poster in (False, True):
            for eligible in (False, True):
                n += 1
                movie_id = await _scoped_movie(
                    db_session, n, state, poster=poster, eligible=eligible
                )
                if eligible and not poster and state in ("none", "answered", "masked"):
                    expected.append(movie_id)

    from marquee.jobs.handlers.poster_run import scope_movies

    assert await scope_movies(db_session, "needs-poster") == expected
    preview = await client.get(
        "/api/runs/batch/preview", headers=headers, params={"scope": "needs-poster"}
    )
    assert preview.status_code == 200
    assert preview.json() == {"scope": "needs-poster", "movies": len(expected)}
    # Every scope can be previewed, and counts what a batch of it would cover.
    for scope in runs.SCOPES:
        answer = await client.get(
            "/api/runs/batch/preview", headers=headers, params={"scope": scope}
        )
        assert answer.json()["movies"] == len(await scope_movies(db_session, scope))
    bad = await client.get("/api/runs/batch/preview", headers=headers, params={"scope": "x"})
    assert bad.status_code == 422
    assert (await client.get("/api/runs/batch/preview", headers=headers)).status_code == 422

    queued = await client.post("/api/runs/batch", headers=headers, json={"scope": "needs-poster"})
    assert queued.status_code == 202
    assert (queued.json()["movies"], queued.json()["queued"]) == (len(expected), len(expected))
    children = await db_session.scalars(
        select(Job.payload["movie_id"].as_integer()).where(
            Job.parent_id == queued.json()["batch"]["id"]
        )
    )
    assert sorted(children) == sorted(expected)
    # The movies now being run leave the scope: the count falls to nothing.
    after = await client.get(
        "/api/runs/batch/preview", headers=headers, params={"scope": "needs-poster"}
    )
    assert after.json()["movies"] == 0


async def test_deployment_backup_image_route_serves_verified_backup_and_thumbnail(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io

    from PIL import Image

    from marquee.artwork import backup
    from marquee.config import settings
    from marquee.db.models import Deployment

    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    buf = io.BytesIO()
    Image.new("RGB", (400, 600), color=(40, 80, 120)).save(buf, format="JPEG")
    poster_bytes = buf.getvalue()
    sha = backup.sha256_of(poster_bytes)

    movie = Movie(
        radarr_id=888,
        title="Backup Movie",
        sort_title="backup movie",
        year=2020,
        radarr_path="/radarr/Backup Movie",
        has_file=True,
        is_present=True,
        last_seen_at=NOW,
    )
    db_session.add(movie)
    await db_session.flush()
    key = backup.store(poster_bytes, movie.id, tmp_path / "backups")
    dep = Deployment(
        movie_id=movie.id,
        artwork_kind="poster",
        action="deploy",
        initiated_by="owner",
        file_name="poster.jpg",
        new_sha256="1" * 64,
        new_size_bytes=123,
        previous_sha256=sha,
        previous_origin="library",
        backup_file=key,
    )
    no_backup = Deployment(
        movie_id=movie.id,
        artwork_kind="poster",
        action="deploy",
        initiated_by="owner",
        file_name="poster.jpg",
        new_sha256="2" * 64,
        new_size_bytes=123,
        previous_sha256=None,
        previous_origin=None,
        backup_file=None,
    )
    db_session.add_all([dep, no_backup])
    await db_session.commit()

    listed = (
        await client.get("/api/deployments", params={"movie_id": movie.id}, headers=headers)
    ).json()["items"]
    by_id = {item["id"]: item for item in listed}
    assert by_id[dep.id]["backup_image_url"] == f"/api/deployments/{dep.id}/backup"
    assert by_id[no_backup.id]["backup_image_url"] is None

    full = await client.get(f"/api/deployments/{dep.id}/backup", headers=headers)
    assert full.status_code == 200 and full.content == poster_bytes
    cached = await client.get(
        f"/api/deployments/{dep.id}/backup",
        headers={**headers, "If-None-Match": full.headers["etag"]},
    )
    assert cached.status_code == 304

    thumb = await client.get(
        f"/api/deployments/{dep.id}/backup", params={"width": 160}, headers=headers
    )
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(thumb.content)) as im:
        assert im.size[0] == 160

    assert (
        await client.get(f"/api/deployments/{no_backup.id}/backup", headers=headers)
    ).status_code == 404
    assert (await client.get("/api/deployments/99999/backup", headers=headers)).status_code == 404


async def test_a_run_says_each_candidate_s_source_and_mediux_s_creator(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    asset = "fc8b7510-6738-45b7-97bb-cfddd3612f70"
    run = await db_session.get(PosterRun, ids["run"])
    assert run is not None
    run.providers = {
        "tmdb": {"state": "asked", "reason": None, "found": 3, "downloaded": 2, "errors": 0},
        "fanart": {"state": "skipped", "reason": "No project key", "found": 0},
        "mediux": {"state": "asked", "found": 1, "downloaded": 1, "errors": 0},
    }
    db_session.add(
        RunCandidate(
            run_id=ids["run"],
            source_file=f"mediux-{asset}.jpg",
            provider="mediux",
            provider_ref=asset,
            provider_meta={"creator_username": "sexten", "width": 2000},
            rejection_reason="text_heavy",
        )
    )
    await db_session.commit()

    body = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()

    by_file = {c["source_file"]: c for c in body["candidates"]}
    assert (by_file["pick.jpg"]["provider"], by_file["pick.jpg"]["creator"]) == ("tmdb", None)
    mediux = by_file[f"mediux-{asset}.jpg"]
    assert (mediux["provider"], mediux["creator"]) == ("mediux", "sexten")
    assert body["providers"]["fanart"] == {
        "state": "skipped",
        "reason": "No project key",
        "found": 0,
        "downloaded": 0,
        "errors": 0,
    }
    evidence = await client.get(
        f"/api/runs/{ids['run']}/candidates/{mediux['id']}/evidence", headers=headers
    )
    assert (evidence.json()["provider"], evidence.json()["creator"]) == ("mediux", "sexten")


async def test_a_request_no_page_sends_is_refused_in_two_words(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    """The model's own refusal, without the validation library's lead-in or what was sent."""
    refused = await client.post("/api/runs/batch", headers=headers, json={"limit": 3})
    assert refused.status_code == 422
    assert refused.json() == {
        "detail": [{"type": "value_error", "loc": ["body"], "msg": "Invalid request"}]
    }


# ── Unranked runs ─────────────────────────────────────────────────────────


async def _unranked(session: AsyncSession, make: Callable[..., Any]) -> dict[str, Any]:
    movie = _movie(1, "Alpha")
    session.add(movie)
    await session.commit()
    return {"movie": movie.id, **await make(session, movie.id)}


async def test_an_unranked_run_gives_its_posters_by_design_and_nothing_measured(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    runs_dir: Path,
    unranked_run: Callable[..., Any],
) -> None:
    ids = await _unranked(db_session, unranked_run)
    url = f"/api/runs/{ids['run']}"
    body = (await client.get(url, headers=headers)).json()

    assert (body["run_type"], body["ranked_count"], body["counts"]) == (
        "unranked",
        None,
        {"posters": 3, "designs": 2},
    )
    assert (body["text_profile"], body["scorer_name"], body["blind"]) == (None, None, None)
    shown = [c for c in body["candidates"] if c["group"] == "shown"]
    assert [(c["source_file"], c["stack"]) for c in shown] == [
        ("one-a.jpg", "1A"),
        ("one-b.jpg", "1B"),
        ("fanart-7.jpg", "2A"),
    ]
    for c in shown:
        assert (c["rank"], c["final_score"], c["score_parts"], c["reason"]) == (
            None,
            None,
            None,
            None,
        )
        assert c["is_pick"] is False and c["size"] == {"width": 2000, "height": 3000}
        assert c["image_url"] == f"{url}/candidates/{c['id']}/image"
        assert c["large_image_url"] is None
    assert [c["source_file"] for c in body["candidates"][3:]] == ["small.jpg", "twin.jpg"]
    (item,) = (await client.get("/api/runs", headers=headers)).json()["items"]
    assert item["run_type"] == "unranked"

    evidence = await client.get(f"{url}/candidates/{ids['one-a.jpg']}/evidence", headers=headers)
    assert evidence.status_code == 409
    assert evidence.json()["detail"] == "Not available: The run is unranked"
    resort = await client.post(f"{url}/resort", headers=headers)
    assert resort.status_code == 409
    assert resort.json()["detail"] == "Not sorted: The run is unranked"


async def test_a_ranked_run_says_so_and_its_posters_have_no_size(
    client: AsyncClient, db_session: AsyncSession, headers: dict, runs_dir: Path
) -> None:
    ids = await _run(db_session, runs_dir)
    body = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()
    assert body["run_type"] == "ranked"
    assert {c["size"] for c in body["candidates"]} == {None}
    assert "shown" not in {c["group"] for c in body["candidates"]}


@pytest.fixture
def originals(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every source sends a 2000 px poster; the addresses asked for are kept."""
    asked: list[str] = []

    async def fetch(_client: object, url: str) -> httpx.Response:
        asked.append(url.rsplit("/", 1)[1])
        await asyncio.sleep(0.05)
        out = io.BytesIO()
        Image.new("RGB", (2000, 3000), (10, 90, 160)).save(out, format="JPEG")
        return httpx.Response(200, content=out.getvalue(), headers={"content-type": "image/jpeg"})

    monkeypatch.setattr(large, "get_image", fetch)
    return asked


async def test_a_large_copy_is_fetched_once_when_asked_for_and_then_served(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    runs_dir: Path,
    unranked_run: Callable[..., Any],
    originals: list[str],
) -> None:
    ids = await _unranked(db_session, unranked_run)
    image = f"/api/runs/{ids['run']}/candidates/{ids['one-b.jpg']}/image/large"
    ask = f"/api/runs/{ids['run']}/candidates/{ids['one-b.jpg']}/large"
    assert (await client.get(image, headers=headers)).status_code == 404

    both = await asyncio.gather(*(client.post(ask, headers=headers) for _ in range(2)))
    later = await client.post(ask, headers=headers)

    for answer in (*both, later):
        assert (answer.status_code, answer.json()) == (200, {"large_image_url": image})
    assert originals == ["one-b.jpg"]
    served = await client.get(image, headers=headers)
    assert served.status_code == 200
    with Image.open(io.BytesIO(served.content)) as picture:
        assert picture.size == (1500, 2250)
    body = (await client.get(f"/api/runs/{ids['run']}", headers=headers)).json()
    copies = {c["source_file"]: c["large_image_url"] for c in body["candidates"]}
    assert copies["one-b.jpg"] == image and copies["one-a.jpg"] is None


async def test_a_large_copy_is_refused_with_its_reason(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    runs_dir: Path,
    unranked_run: Callable[..., Any],
    originals: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = await _unranked(db_session, unranked_run)

    async def ask(run: int, candidate: int) -> tuple[int, str]:
        answer = await client.post(f"/api/runs/{run}/candidates/{candidate}/large", headers=headers)
        return answer.status_code, answer.json()["detail"]

    assert await ask(999, ids["one-a.jpg"]) == (404, "Poster not found")
    assert await ask(ids["run"], 999) == (404, "Poster not found")
    for hidden in ("small.jpg", "twin.jpg"):
        assert await ask(ids["run"], ids[hidden]) == (
            409,
            "Large copy: The run shows no such poster",
        )
    assert originals == []

    async def away(_client: object, _url: str) -> httpx.Response:
        raise httpx.ConnectError("no answer")

    monkeypatch.setattr(large, "get_image", away)
    assert await ask(ids["run"], ids["one-a.jpg"]) == (
        409,
        "Large copy not fetched: The source did not send the poster",
    )
    shutil.rmtree(ids["folder"])
    assert await ask(ids["run"], ids["one-a.jpg"]) == (404, "Run folder not found")
    run = await db_session.get(PosterRun, ids["run"])
    assert run is not None
    run.run_type = "ranked"
    await db_session.commit()
    assert await ask(ids["run"], ids["one-a.jpg"]) == (
        409,
        "Large copy: Only available for an unranked run",
    )


async def test_a_poster_and_its_deployment_say_they_are_unranked(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict,
    runs_dir: Path,
    unranked_run: Callable[..., Any],
) -> None:
    ids = await _unranked(db_session, unranked_run)
    sha = "d" * 64
    db_session.add_all(
        [
            Artwork(
                movie_id=ids["movie"],
                artwork_kind="poster",
                file_name="poster.jpg",
                sha256=sha,
                size_bytes=9,
                file_modified_at=NOW,
                origin="marquee",
                first_seen_at=NOW,
                last_seen_at=NOW,
            ),
            Deployment(
                movie_id=ids["movie"],
                artwork_kind="poster",
                action="deploy",
                initiated_by="owner",
                run_id=ids["run"],
                run_type="unranked",
                file_name="poster.jpg",
                new_sha256=sha,
                new_size_bytes=9,
            ),
        ]
    )
    await db_session.commit()
    movie = (await client.get(f"/api/movies/{ids['movie']}", headers=headers)).json()
    listed = (await client.get("/api/movies", headers=headers)).json()["items"]
    assert movie["poster_unranked"] is True and listed[0]["poster_unranked"] is True
    (deployment,) = (await client.get("/api/deployments", headers=headers)).json()["items"]
    assert deployment["run_type"] == "unranked"
