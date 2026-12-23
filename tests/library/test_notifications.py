"""Notifications: what is recorded when, what a message may say, the watchers, and the
sender. Against a real PostgreSQL server (see tests/conftest.py)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee.db.engine import create_session_factory
from marquee.db.models import Job, Movie, Notification, NotificationTarget
from marquee.integrations.notify import client
from marquee.jobs import batch, queue
from marquee.library import notification_settings as switches
from marquee.library import notifications

pytestmark = pytest.mark.db

HOOK = "http://receiver.local:9999/hook/secret-path-4f2a"
NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
LEAKY = "TMDB: TMDB request timed out. /mnt/library/Movies/Heat (1995)/poster.jpg key abc123secret"


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


@pytest.fixture
async def session(sessions: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with sessions() as session:
        yield session


async def _target(session: AsyncSession, kind: str = "webhook", address: str = HOOK) -> None:
    await notifications.save_target(session, kind, address)


async def _movie(session: AsyncSession, n: int, title: str = "Heat") -> int:
    movie = Movie(
        radarr_id=n,
        title=title,
        sort_title=title.lower(),
        year=1995,
        radarr_path=f"/radarr/{title} {n}",
        has_file=True,
        tmdb_id=n,
        last_seen_at=NOW,
    )
    session.add(movie)
    await session.flush()
    return movie.id


async def _running(
    session: AsyncSession, kind: str, payload: dict, *, attempts: int = 1, parent: int | None = None
) -> int:
    job = Job(
        kind=kind,
        job_class="gpu",
        state="running",
        payload=payload,
        attempt=1,
        max_attempts=attempts,
        parent_id=parent,
    )
    session.add(job)
    await session.commit()
    return job.id


async def _messages(session: AsyncSession) -> list[Notification]:
    rows = list(
        await session.scalars(
            select(Notification).order_by(Notification.id),
            execution_options={"populate_existing": True},
        )
    )
    await session.commit()
    return rows


# ── What a message may say ────────────────────────────────────────────────


def test_a_reason_never_copies_the_error() -> None:
    reason = notifications.reason_of(LEAKY)
    assert reason == "TMDB did not answer"
    assert notifications.reason_of("something nobody expected at /srv/x") == "See the Activity page"
    assert notifications.reason_of(None) == "See the Activity page"
    for _pattern, words in notifications.REASONS:
        assert "/" not in words


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            "2010 has no TMDB details yet. Sync the library first.",
            "No TMDB details yet. Sync the library.",
        ),
        (
            "TMDB refused the token. Check it in Settings, Connections.",
            "TMDB refused the token",
        ),
        ("TMDB request timed out", "TMDB did not answer"),
        ("TMDB unreachable", "TMDB did not answer"),
        ("TMDB answered HTTP 503", "TMDB did not answer"),
        ("Radarr refused the API key (HTTP 401)", "Radarr refused the API key"),
        ("Radarr answered HTTP 403", "Radarr refused the API key"),
        ("Radarr unreachable at http://radarr.example:7878", "Radarr did not answer"),
        ("Radarr request timed out", "Radarr did not answer"),
        # A bare number is not a status code.
        ("TMDB candidate 550123 has no image", "See the Activity page"),
        ("TMDB answered HTTP 404", "See the Activity page"),
        ("Radarr movie 4013: nothing", "See the Activity page"),
        ("TMDB is not set. Enter its token in Settings, Connections.", "TMDB is not set"),
        (
            "TMDB token unreadable. Enter it again in Settings, Connections.",
            "TMDB token unreadable",
        ),
        ("Library folders are not set", "Library folders are not set"),
        (
            "No library folder covers /data/movies/Dune (2021). Check the library folders in "
            "Settings, Connections.",
            "Movie folder not found",
        ),
        ("The movie folder of Dune is missing", "Movie folder not found"),
        ("Dune has no movie folder", "Movie folder not found"),
        ("Dune has no movie file, so it has no folder for a poster", "Movie folder not found"),
        ("The GPU process died (signal 9, SIGKILL)", "The GPU process stopped"),
        ("The worker stopped while the job was running", "The worker stopped while it ran"),
        (
            "Unexpected error ([Errno 5] Input/output error: '/mnt/x/poster.jpg')",
            "The library share did not answer",
        ),
        (
            "The library share did not answer within 30 s. Check that it is mounted.",
            "The library share did not answer",
        ),
        (
            "The folder of Smile (2022) is read-only, so its poster cannot be deployed",
            "The movie folder is read-only",
        ),
        (
            "Marquee has no permission to write to the folder of Smile (2022)",
            "Marquee has no permission to write to the movie folder",
        ),
        ("pg_dump failed (exit 1)", "Database backup failed"),
        ("pg_dump timed out after 3600 s", "Database backup failed"),
        ("Timed out after 1800 s", "Timed out"),
        ("Deployment not found", "See the Activity page"),
        ("a sentence about tmdb with no failure in it", "See the Activity page"),
    ],
)
def test_reasons_are_specific(error: str, reason: str) -> None:
    assert notifications.reason_of(error) == reason


def test_every_event_has_a_sample() -> None:
    samples = notifications.samples()
    assert set(samples) == set(switches.EVENTS)
    assert samples["lost_connection"].title == "Radarr: Unreachable"


async def test_a_failed_run_says_neither_the_path_nor_the_key(session: AsyncSession) -> None:
    await _target(session)
    movie = await _movie(session, 1)
    job_id = await _running(session, "poster_run", {"movie_id": movie})
    await queue.fail(session, job_id, LEAKY, permanent=True)
    (row,) = await _messages(session)
    assert (row.event, row.title, row.body) == (
        "failed_run",
        "Run failed: Heat (1995)",
        "Reason: TMDB did not answer",
    )
    for secret in ("/mnt", "poster.jpg", "abc123secret"):
        assert secret not in row.title + row.body + json.dumps(row.data)


# ── When something is recorded ────────────────────────────────────────────


async def test_nothing_is_recorded_without_a_destination(session: AsyncSession) -> None:
    movie = await _movie(session, 1)
    job_id = await _running(session, "poster_run", {"movie_id": movie})
    await queue.fail(session, job_id, "boom", permanent=True)
    assert await _messages(session) == []


async def test_a_retry_a_cancel_and_a_blind_run_send_nothing(session: AsyncSession) -> None:
    await _target(session)
    movie = await _movie(session, 1)
    retried = await _running(session, "poster_run", {"movie_id": movie}, attempts=3)
    assert await queue.fail(session, retried, "TMDB timed out") == "queued"
    cancelled = await _running(session, "poster_run", {"movie_id": movie})
    await queue.mark_cancelled(session, cancelled, "asked")
    blind = await _running(session, "poster_run_masked", {"movie_id": movie})
    await queue.fail(session, blind, "boom", permanent=True)
    assert await _messages(session) == []


async def test_a_switch_that_is_off_records_nothing(session: AsyncSession) -> None:
    await _target(session)
    await switches.save(session, {"failed_backup": False})
    job_id = await _running(session, "db_backup", {})
    await queue.fail(session, job_id, "pg_dump: error", permanent=True)
    assert await _messages(session) == []


async def test_a_failed_backup_says_when_the_last_good_one_was(session: AsyncSession) -> None:
    await _target(session)
    session.add(
        Job(
            kind="db_backup",
            job_class="maintenance",
            state="succeeded",
            finished_at=datetime(2026, 12, 15, 17, 42, tzinfo=UTC),
        )
    )
    await session.commit()
    job_id = await _running(session, "db_backup", {})
    await queue.fail(session, job_id, "pg_dump: could not write /data/backups/x", permanent=True)
    (row,) = await _messages(session)
    assert (row.title, row.body) == (
        "Database backup failed",
        "Last successful backup: 2026-12-15 17:42 UTC",
    )


async def test_a_failed_write_and_a_step_aside(session: AsyncSession) -> None:
    await _target(session)
    movie = await _movie(session, 1, "Signs")
    stepped = await _running(session, "poster_deploy", {"movie_id": movie, "initiated_by": "owner"})
    await queue.succeed(session, stepped, {"skipped": "superseded by job 9"})
    failed = await _running(session, "poster_restore", {"movie_id": movie, "deployment_id": 1})
    await queue.fail(session, failed, "Input/output error: /mnt/x", permanent=True)
    (row,) = await _messages(session)
    assert row.title == "Poster not restored: Signs (1995)"
    assert row.body == "Reason: The library share did not answer"


async def test_a_policy_write_only_when_the_switch_is_on_and_a_poster_was_written(
    session: AsyncSession,
) -> None:
    await _target(session)
    movie = await _movie(session, 1)
    payload = {"movie_id": movie, "candidate_id": 999, "initiated_by": "policy"}
    first = await _running(session, "poster_deploy", payload)
    await queue.succeed(session, first, {"outcome": "written"})
    assert await _messages(session) == []  # the switch is off by default
    await switches.save(session, {"policy_write": True})
    nothing = await _running(session, "poster_deploy", payload)
    await queue.succeed(session, nothing, {"outcome": "already_in_place"})
    owner = await _running(session, "poster_deploy", {**payload, "initiated_by": "owner"})
    await queue.succeed(session, owner, {"outcome": "written"})
    assert await _messages(session) == []
    written = await _running(session, "poster_deploy", payload)
    await queue.succeed(session, written, {"outcome": "written"})
    (row,) = await _messages(session)
    assert (row.title, row.body) == ("Poster deployed: Heat (1995)", "Deploy policy: Off")
    assert row.next_attempt_at > datetime.now(UTC)  # held a minute for the batch's next one


async def test_one_message_for_a_batch_of_failures_and_one_for_its_reviews(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _target(session)
    await switches.save(session, {"ready_for_review": True})
    movies = [await _movie(session, n, f"Movie {n}") for n in range(1, 8)]
    from marquee.jobs.handlers.poster_run import POSTER_RUN

    parent, children = await batch.enqueue_batch(
        session, [(POSTER_RUN, {"movie_id": m}) for m in movies], payload={}
    )
    # Every movie whose run succeeded with posters is in the Review list here.
    monkeypatch.setattr(notifications, "_in_review", _all_in_review)
    for index, child in enumerate(children):
        await session.execute(update(Job).where(Job.id == child.id).values(state="running"))
        await session.commit()
        if index < 6:
            await queue.fail(session, child.id, "TMDB timed out", permanent=True)
        else:
            await queue.succeed(session, child.id, {"ranked_total": 4})
        if index < len(children) - 1:
            assert await _messages(session) == []
    failed, ready = await _messages(session)
    assert failed.title == "Runs failed: 6 movies"
    assert (
        failed.body
        == "Movies: Movie 1 (1995), Movie 2 (1995), Movie 3 (1995), Movie 4 (1995), Movie 5 (1995) and 1 more"
    )
    assert ready.title == "Ready for review: Movie 7 (1995)"
    del parent


async def _all_in_review(session: AsyncSession, movie_ids: list[int]) -> list[int]:
    return list(movie_ids)


async def test_a_job_ends_even_when_recording_breaks(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _target(session)

    async def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("the outbox is broken")

    monkeypatch.setattr(notifications, "_job_finished", broken)
    job_id = await _running(session, "db_backup", {})
    assert await queue.fail(session, job_id, "x", permanent=True) == "failed"
    job = await session.get(Job, job_id)
    assert job is not None and job.state == "failed"


# ── The watchers ──────────────────────────────────────────────────────────


async def test_two_failed_checks_make_one_message_and_a_success_the_recovery(
    session: AsyncSession,
) -> None:
    await _target(session)
    t = NOW
    await notifications.connection_checked(session, "radarr", "unreachable", t)
    assert await _messages(session) == []
    await notifications.connection_checked(
        session, "radarr", "unreachable", t + timedelta(minutes=15)
    )
    await notifications.connection_checked(
        session, "radarr", "unreachable", t + timedelta(minutes=30)
    )
    (problem,) = await _messages(session)
    assert (problem.title, problem.body) == ("Radarr: Unreachable", "Since: 2026-12-17 12:00 UTC")
    await notifications.connection_checked(session, "radarr", "connected", t + timedelta(hours=1))
    await notifications.connection_checked(session, "radarr", "connected", t + timedelta(hours=2))
    _, back = await _messages(session)
    assert (back.title, back.tone) == ("Radarr: Connected", "recovered")
    # A refused key is a failure with its own words, and a new episode.
    for minutes in (0, 15):
        await notifications.connection_checked(
            session, "radarr", "key_refused", t + timedelta(hours=3, minutes=minutes)
        )
    assert (await _messages(session))[-1].title == "Radarr: Key refused"


async def test_the_worker_rule_with_a_clock_and_restarts(session: AsyncSession) -> None:
    await _target(session)
    t = NOW
    watch = notifications.WorkerWatch()
    await watch.step(session, present=False, queued=2, now=t)
    await watch.step(session, present=False, queued=2, now=t + timedelta(minutes=4))
    # The API restarts inside the five minutes: it counts afresh.
    watch = notifications.WorkerWatch()
    await watch.step(session, present=False, queued=2, now=t + timedelta(minutes=6))
    assert await _messages(session) == []
    await watch.step(session, present=False, queued=2, now=t + timedelta(minutes=11))
    (stopped,) = await _messages(session)
    assert (stopped.title, stopped.body) == (
        "Worker: Stopped",
        "Since: 2026-12-17 12:06 UTC · Queued: 2",
    )
    # Another restart while it is stopped does not send it again.
    watch = notifications.WorkerWatch()
    for minutes in (12, 20, 40):
        await watch.step(session, present=False, queued=2, now=t + timedelta(minutes=minutes))
    assert len(await _messages(session)) == 1
    await watch.step(session, present=True, queued=0, now=t + timedelta(minutes=41))
    await watch.step(session, present=True, queued=0, now=t + timedelta(minutes=42))
    _, running = await _messages(session)
    assert running.title == "Worker: Running"


# ── The sender ────────────────────────────────────────────────────────────


def _receiver(answers: list[httpx.Response]) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answers.pop(0) if answers else httpx.Response(204)

    return httpx.MockTransport(handle), seen


async def _one_pending(session: AsyncSession) -> None:
    await _target(session)
    job_id = await _running(session, "db_backup", {})
    await queue.fail(session, job_id, "x", permanent=True)


async def test_a_message_is_sent_once_and_recorded(
    session: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    await _one_pending(session)
    transport, seen = _receiver([])
    assert await notifications.send_due(sessions, transport=transport) == 1
    assert await notifications.send_due(sessions, transport=transport) == 0
    (row,) = await _messages(session)
    assert (row.state, row.attempts, row.outcome) == ("sent", 1, "Delivered")
    body = json.loads(seen[0].content)
    assert body["title"] == "Database backup failed" and body["state"] == "problem"
    target = await session.scalar(
        select(NotificationTarget), execution_options={"populate_existing": True}
    )
    assert target.last_outcome == "Delivered"
    # Marquee's own lines never hold it (httpx's, which do, are held at WARNING by
    # marquee.logging, as the next test shows).
    assert not [
        r for r in caplog.records if r.name.startswith("marquee") and HOOK in r.getMessage()
    ]
    assert HOOK not in repr(target)


def test_httpx_request_lines_stay_out_of_the_logs() -> None:
    from marquee import logging as marquee_logging

    assert "httpx" in marquee_logging._WARNING_ONLY


async def test_two_senders_at_once_send_one_message(
    session: AsyncSession, sessions: async_sessionmaker[AsyncSession]
) -> None:
    await _one_pending(session)
    seen: list[httpx.Request] = []

    async def slow(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        await asyncio.sleep(0.3)
        return httpx.Response(204)

    transport = httpx.MockTransport(slow)
    counts = await asyncio.gather(
        notifications.send_due(sessions, transport=transport),
        notifications.send_due(sessions, transport=transport),
    )
    assert sorted(counts) == [0, 1] and len(seen) == 1


async def test_429_waits_and_the_third_failure_stops(
    session: AsyncSession, sessions: async_sessionmaker[AsyncSession]
) -> None:
    await _one_pending(session)
    clock = [datetime.now(UTC)]
    transport, seen = _receiver(
        [
            httpx.Response(429, headers={"retry-after": "600"}),
            httpx.Response(500),
            httpx.Response(500),
        ]
    )
    await notifications.send_due(sessions, now=lambda: clock[0], transport=transport)
    (row,) = await _messages(session)
    assert row.state == "pending" and row.next_attempt_at >= clock[0] + timedelta(seconds=600)
    clock[0] += timedelta(minutes=9)
    assert await notifications.send_due(sessions, now=lambda: clock[0], transport=transport) == 0
    for _ in range(2):
        clock[0] += timedelta(minutes=11)
        await notifications.send_due(sessions, now=lambda: clock[0], transport=transport)
    (row,) = await _messages(session)
    assert (row.state, row.attempts) == ("failed", 3) and len(seen) == 3
    target = await session.scalar(
        select(NotificationTarget), execution_options={"populate_existing": True}
    )
    assert target.last_outcome == "Failed after 3 attempts: Refused (HTTP 500)"


async def test_a_late_message_is_dropped_and_an_unreachable_one_fails_no_job(
    session: AsyncSession, sessions: async_sessionmaker[AsyncSession]
) -> None:
    await _one_pending(session)
    later = datetime.now(UTC) + timedelta(hours=25)
    transport, seen = _receiver([])
    await notifications.send_due(sessions, now=lambda: later, transport=transport)
    (row,) = await _messages(session)
    assert row.state == "dropped" and seen == []


async def test_an_unreadable_address_fails_the_message(
    session: AsyncSession, sessions: async_sessionmaker[AsyncSession]
) -> None:
    await _one_pending(session)
    await session.execute(update(NotificationTarget).values(address=b"not-a-token"))
    await session.commit()
    await notifications.send_due(sessions, transport=_receiver([])[0])
    (row,) = await _messages(session)
    assert (row.state, row.outcome) == ("failed", "Address unreadable")


async def test_removing_a_destination_drops_its_messages(
    session: AsyncSession, sessions: async_sessionmaker[AsyncSession]
) -> None:
    await _one_pending(session)
    assert await notifications.remove_target(session, "webhook")
    assert await _messages(session) == []
    assert not await notifications.remove_target(session, "webhook")


def test_a_saved_address_is_encrypted_and_hinted() -> None:
    assert client.check_address("webhook", HOOK) == HOOK


async def test_a_message_whose_send_raises_does_not_block_the_queue(
    session: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    await _target(session)
    for _ in range(2):
        job_id = await _running(session, "db_backup", {})
        await queue.fail(session, job_id, "x", permanent=True)
    first, second = await _messages(session)
    real = client.send
    calls: list[int] = []

    async def send(kind: str, address: str, message: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError(f"cannot send to {address}")
        return await real(kind, address, message, **kwargs)

    monkeypatch.setattr(notifications.client, "send", send)
    transport, seen = _receiver([])
    await notifications.send_due(sessions, transport=transport)
    rows = {row.id: row for row in await _messages(session)}
    raised = rows[first.id]
    assert (raised.state, raised.attempts, raised.outcome) == ("pending", 1, client.NOT_SENT)
    assert raised.next_attempt_at > datetime.now(UTC)
    assert rows[second.id].state == "sent" and len(seen) == 1
    # Marquee's own lines name only the error's type (httpx is held at WARNING in production).
    ours = [r.getMessage() for r in caplog.records if r.name.startswith("marquee")]
    assert "RuntimeError" in " ".join(ours) and all(HOOK not in line for line in ours)
    assert all(r.exc_info is None for r in caplog.records if r.name.startswith("marquee"))


async def test_a_policy_write_never_waits_for_a_message_being_sent(
    session: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The batch's pending message is locked by the sender (mid-request): the next write of
    the batch does not wait for it, and gets a message of its own."""
    await _target(session)
    await switches.save(session, {"policy_write": True})
    movie = await _movie(session, 1)

    async def group(session: AsyncSession, job: Job) -> str:
        return "batch:7"

    monkeypatch.setattr(notifications, "_policy_group", group)
    payload = {"movie_id": movie, "candidate_id": 999, "initiated_by": "policy"}
    first = await _running(session, "poster_deploy", payload)
    await queue.succeed(session, first, {"outcome": "written"})
    (held,) = await _messages(session)

    async with sessions() as sender:
        await sender.scalar(
            select(Notification).where(Notification.id == held.id).with_for_update()
        )
        second = await _running(session, "poster_deploy", payload)
        await asyncio.wait_for(queue.succeed(session, second, {"outcome": "written"}), timeout=5)
        await sender.rollback()
    rows = await _messages(session)
    assert [row.key for row in rows] == [
        "policy_write:batch:7",
        f"policy_write:batch:7:job:{second}",
    ]
    assert rows[0].data["labels"] == ["Heat (1995)"]


async def test_single_failed_batch_run_includes_reason_and_single_review_includes_ranked(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _target(session)
    await switches.save(session, {"ready_for_review": True})
    m1 = await _movie(session, 1, "Dune")
    m2 = await _movie(session, 2, "Heat")
    from marquee.jobs.handlers.poster_run import POSTER_RUN

    _, children = await batch.enqueue_batch(
        session, [(POSTER_RUN, {"movie_id": m1}), (POSTER_RUN, {"movie_id": m2})], payload={}
    )
    monkeypatch.setattr(notifications, "_in_review", _all_in_review)
    for child in children:
        await session.execute(update(Job).where(Job.id == child.id).values(state="running"))
    await session.commit()
    await queue.fail(session, children[0].id, "TMDB timed out", permanent=True)
    await queue.succeed(session, children[1].id, {"ranked_total": 7})

    failed, ready = await _messages(session)
    assert failed.title == "Run failed: Dune (1995)"
    assert failed.body == "Reason: Timed out"
    assert ready.title == "Ready for review: Heat (1995)"
    assert ready.body == "Ranked: 7"


async def test_key_unreadable_connection_notification_uses_specific_label(
    session: AsyncSession,
) -> None:
    await _target(session)
    for minutes in (0, 15):
        await notifications.connection_checked(
            session, "radarr", notifications.STATUS_KEY_UNREADABLE, NOW + timedelta(minutes=minutes)
        )
    (problem,) = await _messages(session)
    assert problem.title == "Radarr: Key unreadable"


async def test_a_message_and_mediux_s_check_go_through_the_proxy(
    fake_proxy: Any, plain_site: Any
) -> None:
    from marquee.integrations.http_proxy import ProxySettings

    plain_site.answers["/in"] = (200, {}, b"")
    fake_proxy.routes["hooks.example.com"] = ("127.0.0.1", plain_site.port)
    proxy = ProxySettings(kind="http", host="127.0.0.1", port=fake_proxy.port)
    delivery = await notifications.send_test("webhook", "http://hooks.example.com/in", proxy=proxy)
    assert delivery.delivered
    assert plain_site.requests == ["/in"]
    # Mediux is not among the proxy's routes, so it refuses the tunnel.
    status, detail = await notifications.check_mediux(proxy)
    assert (status, detail) == ("unreachable", "No answer from Mediux")
    assert fake_proxy.targets == ["http://hooks.example.com/in", "api.mediux.io:443"]
