"""The job routes against the test database."""

from __future__ import annotations

from datetime import UTC, datetime

import psycopg
import pytest
from httpx import AsyncClient
from sqlalchemy import func, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from marquee.db.engine import create_session_factory
from marquee.db.models import Job, Movie
from marquee.jobs import batch, queue
from marquee.jobs.registry import JobContext, JobKind
from marquee.jobs.store import WORKER_LOCK_KEY


async def _noop(ctx: JobContext) -> None:
    return None


NET = JobKind("fake_net", "network", handler=_noop)
OTHER = JobKind("fake_other", "network", handler=_noop)

ROUTES = [
    ("GET", "/api/jobs"),
    ("GET", "/api/jobs/events"),
    ("GET", "/api/jobs/1"),
    ("GET", "/api/jobs/1/events"),
    ("POST", "/api/jobs/1/cancel"),
    ("POST", "/api/jobs/1/retry"),
    ("POST", "/api/sync"),
    ("GET", "/api/worker"),
    ("GET", "/api/jobs/summary"),
    ("POST", "/api/jobs/1/dismiss"),
]


@pytest.fixture
def headers(api_key: str) -> dict[str, str]:
    return {"X-Api-Key": api_key}


async def _enqueue(db_engine: AsyncEngine, kind: JobKind = NET, **payload: object) -> int:
    async with create_session_factory(db_engine)() as session:
        job, _ = await queue.enqueue(session, kind, dict(payload))
    return job.id


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_every_job_route_needs_the_key(
    offline_client: AsyncClient, method: str, path: str
) -> None:
    response = await offline_client.request(method, path)
    assert response.status_code == 401
    wrong = await offline_client.request(method, path, headers={"X-Api-Key": "wrong"})
    assert wrong.status_code == 401


async def test_no_route_queues_an_arbitrary_kind(
    offline_client: AsyncClient, headers: dict[str, str]
) -> None:
    response = await offline_client.post("/api/jobs", headers=headers, json={"kind": "x"})
    assert response.status_code == 405


@pytest.mark.db
async def test_the_list_is_newest_first_with_filters_and_paging(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    first = await _enqueue(db_engine, title="one")
    second = await _enqueue(db_engine, OTHER)
    third = await _enqueue(db_engine)
    async with create_session_factory(db_engine)() as session:
        await queue.request_cancel(session, first)

    body = (await client.get("/api/jobs", headers=headers)).json()
    assert body["total"] == 3
    assert [job["id"] for job in body["items"]] == [third, second, first]
    one = body["items"][2]
    assert (one["kind"], one["state"], one["payload"], one["job_class"]) == (
        "fake_net",
        "cancelled",
        {"title": "one"},
        "network",
    )

    cancelled = (await client.get("/api/jobs?state=cancelled", headers=headers)).json()
    assert [job["id"] for job in cancelled["items"]] == [first]
    other = (await client.get("/api/jobs?kind=fake_other", headers=headers)).json()
    assert [job["id"] for job in other["items"]] == [second]
    paged = (await client.get("/api/jobs?page=2&page_size=2", headers=headers)).json()
    assert (paged["total"], [job["id"] for job in paged["items"]]) == (3, [first])
    assert (await client.get("/api/jobs?state=lost", headers=headers)).status_code == 422


@pytest.mark.db
async def test_a_batch_lists_its_children(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    async with create_session_factory(db_engine)() as session:
        parent, children = await batch.enqueue_batch(session, [(NET, {}), (NET, {})])

    body = (await client.get(f"/api/jobs?parent_id={parent.id}", headers=headers)).json()

    assert sorted(job["id"] for job in body["items"]) == sorted(c.id for c in children)
    parent_item = (await client.get(f"/api/jobs/{parent.id}", headers=headers)).json()
    assert (parent_item["kind"], parent_item["job_class"]) == ("batch", "batch")


@pytest.mark.db
async def test_one_job_and_its_events(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    job_id = await _enqueue(db_engine)

    job = (await client.get(f"/api/jobs/{job_id}", headers=headers)).json()
    events = (await client.get(f"/api/jobs/{job_id}/events", headers=headers)).json()

    assert (job["id"], job["state"], job["attempt"], job["max_attempts"]) == (
        job_id,
        "queued",
        0,
        1,
    )
    assert [e["type"] for e in events["items"]] == ["queued"]
    assert events["items"][0]["job_id"] == job_id
    assert (await client.get("/api/jobs/999999", headers=headers)).status_code == 404
    assert (await client.get("/api/jobs/999999/events", headers=headers)).status_code == 404


@pytest.mark.db
async def test_the_event_feed_follows_a_cursor(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    first = await _enqueue(db_engine)
    second = await _enqueue(db_engine)

    page = (await client.get("/api/jobs/events?limit=1", headers=headers)).json()
    assert [(e["job_id"], e["type"]) for e in page["items"]] == [(first, "queued")]
    cursor = page["next_after"]
    assert cursor == page["items"][0]["id"]

    rest = (await client.get(f"/api/jobs/events?after={cursor}", headers=headers)).json()
    assert [(e["job_id"], e["type"]) for e in rest["items"]] == [(second, "queued")]

    async with create_session_factory(db_engine)() as session:
        await queue.request_cancel(session, first)
    latest = rest["next_after"]
    newer = (await client.get(f"/api/jobs/events?after={latest}", headers=headers)).json()
    assert [(e["job_id"], e["type"]) for e in newer["items"]] == [(first, "cancelled")]

    idle = (
        await client.get(f"/api/jobs/events?after={newer['next_after']}", headers=headers)
    ).json()
    assert idle == {"items": [], "next_after": newer["next_after"]}


@pytest.mark.db
async def test_cancel_and_retry_answer_409_where_they_should(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    job_id = await _enqueue(db_engine)

    retry_queued = await client.post(f"/api/jobs/{job_id}/retry", headers=headers)
    assert retry_queued.status_code == 409
    assert retry_queued.json()["detail"] == (
        f"Job {job_id}: Queued. Only a failed or canceled job can be retried."
    )

    cancelled = await client.post(f"/api/jobs/{job_id}/cancel", headers=headers)
    assert (cancelled.status_code, cancelled.json()["state"]) == (200, "cancelled")
    again = await client.post(f"/api/jobs/{job_id}/cancel", headers=headers)
    assert again.status_code == 409

    retried = await client.post(f"/api/jobs/{job_id}/retry", headers=headers)
    assert (retried.status_code, retried.json()["state"]) == (200, "queued")
    assert (await client.post("/api/jobs/999999/cancel", headers=headers)).status_code == 404
    assert (await client.post("/api/jobs/999999/retry", headers=headers)).status_code == 404


@pytest.mark.db
async def test_cancelling_a_running_job_asks_it_to_stop(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    job_id = await _enqueue(db_engine)
    async with create_session_factory(db_engine)() as session:
        await queue.claim(session, ["network"])

    asked = (await client.post(f"/api/jobs/{job_id}/cancel", headers=headers)).json()

    assert (asked["state"], asked["cancel_requested"]) == ("running", True)


@pytest.mark.db
async def test_sync_queues_one_job_at_a_time(client: AsyncClient, headers: dict[str, str]) -> None:
    first = await client.post("/api/sync", headers=headers)
    second = await client.post("/api/sync", headers=headers)

    assert first.status_code == 202
    assert (first.json()["kind"], first.json()["state"]) == ("library_sync", "queued")
    assert first.json()["max_attempts"] == 3
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]


@pytest.mark.db
async def test_the_worker_route_reads_the_lock(
    client: AsyncClient, headers: dict[str, str], database_url: str, db_engine: AsyncEngine
) -> None:
    await _enqueue(db_engine)

    idle = (await client.get("/api/worker", headers=headers)).json()
    assert {key: idle[key] for key in ("running", "since", "queued", "running_jobs", "failed")} == {
        "running": False,
        "since": None,
        "queued": 1,
        "running_jobs": 0,
        "failed": 0,
    }
    assert idle["state"] == "offline" and idle["gpu"] is None and idle["active"] == []

    libpq = make_url(database_url).set(drivername="postgresql")
    async with await psycopg.AsyncConnection.connect(
        libpq.render_as_string(hide_password=False), autocommit=True
    ) as holder:
        await holder.execute("SELECT pg_advisory_lock(%s)", [WORKER_LOCK_KEY])
        busy = (await client.get("/api/worker", headers=headers)).json()
    assert busy["running"] is True and busy["since"] is not None
    # No job runs, and no GPU row was written yet: the GPU is asleep since the worker came.
    assert busy["state"] == "standby"
    assert busy["gpu"] == "asleep" and busy["gpu_since"] == busy["since"]


@pytest.mark.db
async def test_a_job_names_the_movie_it_is_about(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    async with create_session_factory(db_engine)() as session:
        heat = Movie(
            radarr_id=7,
            title="Heat",
            sort_title="heat",
            year=1995,
            radarr_path="/radarr/Heat (1995)",
            has_file=True,
            last_seen_at=datetime(2026, 11, 24, tzinfo=UTC),
        )
        session.add(heat)
        await session.commit()
        movie_id = heat.id
    about = await _enqueue(db_engine, movie_id=movie_id)
    other = await _enqueue(db_engine, OTHER)

    body = (await client.get("/api/jobs", headers=headers)).json()
    subjects = {job["id"]: job["subject"] for job in body["items"]}
    assert subjects == {
        about: {"movie_id": movie_id, "title": "Heat", "year": 1995},
        other: None,
    }
    one = (await client.get(f"/api/jobs/{about}", headers=headers)).json()
    assert one["subject"] == {"movie_id": movie_id, "title": "Heat", "year": 1995}
    cancelled = (await client.post(f"/api/jobs/{about}/cancel", headers=headers)).json()
    assert cancelled["subject"]["title"] == "Heat"
    assert (await client.get(f"/api/jobs/{other}", headers=headers)).json()["subject"] is None


@pytest.mark.db
async def test_event_feed_tail_returns_latest_cursor_without_replaying(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    empty = (await client.get("/api/jobs/events", params={"tail": "true"}, headers=headers)).json()
    assert empty == {"items": [], "next_after": 0}

    await _enqueue(db_engine)
    await _enqueue(db_engine, OTHER)
    all_events = (await client.get("/api/jobs/events", headers=headers)).json()
    assert len(all_events["items"]) >= 2

    tailed = (await client.get("/api/jobs/events", params={"tail": "true"}, headers=headers)).json()
    assert tailed == {"items": [], "next_after": all_events["next_after"]}


# ── The Activity page ─────────────────────────────────────────────────────

SYNC = JobKind("library_sync", "network", handler=_noop)


async def _movie(db_engine: AsyncEngine, radarr_id: int, title: str) -> int:
    async with create_session_factory(db_engine)() as session:
        movie = Movie(
            radarr_id=radarr_id,
            title=title,
            sort_title=title.lower(),
            year=2000,
            radarr_path=f"/radarr/{title}",
            has_file=True,
            last_seen_at=datetime(2026, 11, 24, tzinfo=UTC),
        )
        session.add(movie)
        await session.commit()
        return movie.id


async def _fail(db_engine: AsyncEngine, job_id: int) -> None:
    async with create_session_factory(db_engine)() as session:
        await session.execute(
            update(Job).where(Job.id == job_id).values(state="failed", finished_at=func.now())
        )
        await session.commit()


@pytest.mark.db
async def test_several_states_and_kinds_and_top_level(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    alone = await _enqueue(db_engine)
    other = await _enqueue(db_engine, OTHER)
    async with create_session_factory(db_engine)() as session:
        parent, children = await batch.enqueue_batch(session, [(NET, {}), (NET, {})])
    await _fail(db_engine, other)

    top = (await client.get("/api/jobs?top_level=true", headers=headers)).json()
    assert [job["id"] for job in top["items"]] == [parent.id, other, alone]
    assert top["total"] == 3
    states = (
        await client.get("/api/jobs?state=failed&state=running&top_level=true", headers=headers)
    ).json()
    assert [job["id"] for job in states["items"]] == [parent.id, other]
    kinds = (await client.get("/api/jobs?kind=fake_other&kind=batch", headers=headers)).json()
    assert [job["id"] for job in kinds["items"]] == [parent.id, other]
    every = (await client.get("/api/jobs", headers=headers)).json()
    assert every["total"] == 3 + len(children)


@pytest.mark.db
async def test_q_finds_jobs_about_a_movie_by_title(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    heat = await _movie(db_engine, 1, "Heat")
    ronin = await _movie(db_engine, 2, "Ronin")
    about_heat = await _enqueue(db_engine, movie_id=heat)
    await _enqueue(db_engine, OTHER, movie_id=ronin)
    await _enqueue(db_engine, OTHER)
    async with create_session_factory(db_engine)() as session:
        _, children = await batch.enqueue_batch(session, [(SYNC, {"movie_id": heat})])

    found = (await client.get("/api/jobs?q=hEA", headers=headers)).json()
    assert [job["id"] for job in found["items"]] == [children[0].id, about_heat]
    assert found["items"][0]["parent_id"] is not None
    assert (await client.get("/api/jobs?q=%25", headers=headers)).json()["total"] == 0
    assert (await client.get("/api/jobs?q=%20", headers=headers)).json()["total"] == 5


@pytest.mark.db
async def test_a_batch_carries_its_children_counts_while_running_and_after(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    async with create_session_factory(db_engine)() as session:
        parent, children = await batch.enqueue_batch(session, [(NET, {}), (NET, {})])
        claimed = await queue.claim(session, ["network"])
        assert claimed is not None

    running = (await client.get(f"/api/jobs/{parent.id}", headers=headers)).json()
    assert running["children"] == {
        "queued": 1,
        "running": 1,
        "succeeded": 0,
        "failed": 0,
        "cancelled": 0,
        "total": 2,
    }
    async with create_session_factory(db_engine)() as session:
        await queue.succeed(session, claimed.id, None)
        other = await queue.claim(session, ["network"])
        assert other is not None
        await queue.fail(session, other.id, "boom", permanent=True)

    done = (await client.get("/api/jobs?top_level=true", headers=headers)).json()["items"][0]
    assert done["state"] == "failed"
    assert (done["children"]["succeeded"], done["children"]["failed"]) == (1, 1)
    # A batch parent never counts as an issue; its children are not of a registered kind.
    assert done["counts_as_issue"] is False
    child = (await client.get(f"/api/jobs/{children[0].id}", headers=headers)).json()
    assert child["children"] is None


@pytest.mark.db
async def test_dismiss_answers_and_a_retry_clears_it(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    job_id = await _enqueue(db_engine, SYNC)
    assert (await client.post(f"/api/jobs/{job_id}/dismiss", headers=headers)).status_code == 409
    await _fail(db_engine, job_id)
    before = (await client.get(f"/api/jobs/{job_id}", headers=headers)).json()
    assert before["counts_as_issue"] is True and before["dismissed_at"] is None

    first = await client.post(f"/api/jobs/{job_id}/dismiss", headers=headers)
    assert first.status_code == 200
    assert first.json()["dismissed_at"] is not None and first.json()["counts_as_issue"] is False
    second = await client.post(f"/api/jobs/{job_id}/dismiss", headers=headers)
    assert second.status_code == 200 and second.json() == first.json()
    events = (await client.get(f"/api/jobs/{job_id}/events", headers=headers)).json()["items"]
    assert [event["type"] for event in events].count("dismissed") == 1
    feed = (await client.get("/api/jobs/events", headers=headers)).json()["items"]
    assert any(event["type"] == "dismissed" and event["job_id"] == job_id for event in feed)
    assert (await client.post("/api/jobs/99999/dismiss", headers=headers)).status_code == 404

    retried = (await client.post(f"/api/jobs/{job_id}/retry", headers=headers)).json()
    assert retried["dismissed_at"] is None and retried["state"] == "queued"


@pytest.mark.db
async def test_the_summary_route(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    await _enqueue(db_engine)
    body = (await client.get("/api/jobs/summary?tz=Europe/Paris", headers=headers)).json()
    assert body["tz"] == "Europe/Paris"
    assert body["chips"] == {"total": 1, "active": 1, "failed": 0}
    assert body["last_24h"] == {"jobs": 1, "failed": 0}
    assert body["typical_seconds"] == {}
    assert len(body["days"]) == 14 and body["days"][-1]["jobs"] == 1
    for zone in ("Nowhere/Land", "../etc", ""):
        answer = await client.get(f"/api/jobs/summary?tz={zone}", headers=headers)
        assert answer.json()["tz"] == "UTC"
    assert (await client.get("/api/jobs/summary", headers=headers)).json()["tz"] == "UTC"


@pytest.mark.db
async def test_the_order_is_newest_first_unless_asked_for_oldest(
    client: AsyncClient, headers: dict[str, str], db_engine: AsyncEngine
) -> None:
    async with create_session_factory(db_engine)() as session:
        parent, children = await batch.enqueue_batch(session, [(NET, {"n": n}) for n in range(5)])
    ids = [child.id for child in children]
    base = f"/api/jobs?parent_id={parent.id}&page_size=2"

    async def pages(query: str) -> list[int]:
        found: list[int] = []
        for number in (1, 2, 3):
            body = (await client.get(f"{base}{query}&page={number}", headers=headers)).json()
            found += [job["id"] for job in body["items"]]
        return found

    assert await pages("") == ids[::-1]
    assert await pages("&order=newest") == ids[::-1]
    # Oldest first, page after page, with no row repeated or skipped.
    assert await pages("&order=oldest") == ids
    assert (await client.get(f"{base}&order=sideways", headers=headers)).status_code == 422
