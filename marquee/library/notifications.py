"""Notifications: what is said, when, to whom, and the sending of it.

**Recording.** An event writes one row a destination into the outbox (``notifications``) in
the transaction that ends the job, inside a savepoint, so a fault here never undoes or fails
the job; nothing is recorded with no destination set or the event's switch off. The hooks
are :func:`on_job_finished` (called from ``jobs/queue.py::_finished``, which only final
states reach, so a retried attempt is never an end) and :func:`on_batch_finished` (from
``jobs/batch.py::finish_parent_if_done``). The watchers record the lost connection and the
stopped worker.

**What a message says.** Never a raw job error, a path, an address, or a key: stored job
errors are scrubbed of secrets but not of paths, so a failure is mapped to one of
:data:`REASONS`, with "See the Activity page" when none fits. Movie titles are allowed. No
link to Marquee, which would give its address away.

**Sending.** The worker's and the API's process both run :func:`sender_loop`. A row is
claimed with ``FOR UPDATE SKIP LOCKED`` and held while it is sent, so two senders never
send one message; a crash between sending and recording may send it once more. Three
attempts, a minute and then five minutes apart (longer when a 429's Retry-After asks for
it); then the row is failed. A message older than 24 hours is dropped, not sent late.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee.config import remember_secret
from marquee.db.models import (
    Connection,
    Job,
    Movie,
    NotificationTarget,
    NotificationWatch,
    PosterRun,
)
from marquee.db.models.connection import (
    KIND_RADARR,
    STATUS_CONNECTED,
    STATUS_KEY_REFUSED,
    STATUS_UNREACHABLE,
)
from marquee.db.models.connection import (
    KINDS as CONNECTION_KINDS,
)
from marquee.db.models.deployment import INITIATED_BY_POLICY
from marquee.db.models.notification import (
    MESSAGE_DROPPED,
    MESSAGE_FAILED,
    MESSAGE_PENDING,
    MESSAGE_SENT,
    TONE_INFO,
    TONE_PROBLEM,
    TONE_RECOVERED,
    Notification,
)
from marquee.db.models.run import RUN_UNRANKED, RunCandidate
from marquee.fs.secrets import SecretCipher, SecretUnreadableError, hint_of
from marquee.integrations import http_proxy
from marquee.integrations.http_proxy import ProxySettings
from marquee.integrations.notify import client
from marquee.library import app_settings, connections, proxy_settings
from marquee.library import notification_settings as switches
from marquee.library.queries import awaiting_review

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BACKOFF = (timedelta(minutes=1), timedelta(minutes=5))
MAX_AGE = timedelta(hours=24)
POLICY_GATHER = timedelta(minutes=1)
"""A policy write's message waits this long for the batch's next one to join it."""
TITLES_SHOWN = 5
WORKER_GRACE = timedelta(minutes=5)
CONNECTION_FAILURES = 2
CONNECTION_INTERVAL_S = 15 * 60
SEND_INTERVAL_S = 10.0
WORKER_INTERVAL_S = 60.0

ADDRESS_UNREADABLE = "Address unreadable"

KIND_LABELS = {client.KIND_WEBHOOK: "Webhook"}
_POLICY_WORDS = {"off": "Off", "missing": "Missing", "all": "All"}


# ── The fixed list of reasons ─────────────────────────────────────────────

FALLBACK_REASON = "See the Activity page"

REASONS: tuple[tuple[str, str], ...] = (
    (r"worker stopped while the job was running", "The worker stopped while it ran"),
    (r"gpu process died", "The GPU process stopped"),
    (r"out of memory", "Out of memory"),
    (r"no tmdb details", "No TMDB details yet. Sync the library."),
    (r"tmdb is not set", "TMDB is not set"),
    (r"tmdb token unreadable", "TMDB token unreadable"),
    (r"library folders are not set", "Library folders are not set"),
    # The clients' own words (integrations/tmdb, integrations/arr, library/connections.py);
    # a status code counts only where they write one, never a bare number.
    (r"tmdb refused the token|tmdb answered http 40[13]\b", "TMDB refused the token"),
    (
        r"tmdb unreachable|tmdb request timed out|tmdb answered http 5\d\d\b",
        "TMDB did not answer",
    ),
    (
        r"radarr refused the api key|radarr answered http 403\b",
        "Radarr refused the API key",
    ),
    (
        r"radarr unreachable|radarr request timed out|radarr answered http 5\d\d\b",
        "Radarr did not answer",
    ),
    (r"no (active )?taste profile", "No taste profile"),
    (r"no space left", "The disk is full"),
    (r"read-only", "The movie folder is read-only"),
    (r"no permission to write", "Marquee has no permission to write to the movie folder"),
    (r"permission denied", "Permission denied"),
    (
        r"unsupported image format|unreadable image|image unreadable|not an image",
        "The poster file is not a valid image",
    ),
    (
        r"symbolic link|not a regular file|outside (its|the) library folder",
        "Poster location refused",
    ),
    (
        r"no movie file|no movie folder|movie folder of .* is missing|no library folder covers",
        "Movie folder not found",
    ),
    (
        r"input/output error|stale file handle|library share did not answer",
        "The library share did not answer",
    ),
    (r"pg_dump|pg_restore", "Database backup failed"),
    (r"timed out|timeout", "Timed out"),
)
"""Patterns a job error may match (lowercased, searched), and the plain reason a message
gives for them. The first that matches wins; with none, "See the Activity page". The error
itself is never copied into a message."""

_REASONS = tuple((re.compile(pattern), words) for pattern, words in REASONS)


def reason_of(error: str | None) -> str:
    text = (error or "").lower()
    for pattern, words in _REASONS:
        if pattern.search(text):
            return words
    return FALLBACK_REASON


# ── What a message says ───────────────────────────────────────────────────


@dataclass(frozen=True)
class Text:
    tone: str
    title: str
    body: str


def when(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def movie_label(title: str, year: int | None) -> str:
    return f"{title} ({year})" if year else title


def titles_line(labels: Sequence[str]) -> str:
    shown = ", ".join(labels[:TITLES_SHOWN])
    more = len(labels) - TITLES_SHOWN
    return f"{shown} and {more} more" if more > 0 else shown


def failed_runs(labels: Sequence[str], reason: str | None = None) -> Text:
    if len(labels) == 1:
        body = f"Reason: {reason}" if reason else f"Movies: {labels[0]}"
        return Text(TONE_PROBLEM, f"Run failed: {labels[0]}", body)
    return Text(
        TONE_PROBLEM, f"Runs failed: {len(labels)} movies", f"Movies: {titles_line(labels)}"
    )


def failed_write(label: str, restore: bool, reason: str) -> Text:
    verb = "restored" if restore else "deployed"
    return Text(TONE_PROBLEM, f"Poster not {verb}: {label}", f"Reason: {reason}")


def failed_recovery(reason: str) -> Text:
    return Text(TONE_PROBLEM, "Missing poster recovery failed", f"Reason: {reason}")


def failed_backup(last_good: datetime | None) -> Text:
    return Text(
        TONE_PROBLEM,
        "Database backup failed",
        f"Last successful backup: {when(last_good) if last_good else 'None'}",
    )


STATUS_KEY_UNREADABLE = "key_unreadable"

_CONNECTION_WORDS = {
    STATUS_UNREACHABLE: "Unreachable",
    STATUS_KEY_REFUSED: "Key refused",
    STATUS_KEY_UNREADABLE: "Key unreadable",
}


_SERVICE_NAMES = {KIND_RADARR: "Radarr", "tmdb": "TMDB", "fanart": "fanart.tv", "mediux": "Mediux"}


def connection_lost(kind: str, status: str, since: datetime) -> Text:
    name = _SERVICE_NAMES.get(kind, kind)
    return Text(
        TONE_PROBLEM,
        f"{name}: {_CONNECTION_WORDS.get(status, 'Error')}",
        f"Since: {when(since)}",
    )


def connection_back(kind: str, since: datetime) -> Text:
    name = _SERVICE_NAMES.get(kind, kind)
    return Text(TONE_RECOVERED, f"{name}: Connected", f"Since: {when(since)}")


def worker_stopped(since: datetime, queued: int) -> Text:
    return Text(TONE_PROBLEM, "Worker: Stopped", f"Since: {when(since)} · Queued: {queued}")


def worker_running(since: datetime) -> Text:
    return Text(TONE_RECOVERED, "Worker: Running", f"Since: {when(since)}")


def ready_for_review(labels: Sequence[str], counts: str | None = None) -> Text:
    """``counts`` is what one movie's run has to show (:func:`_to_review`)."""
    if len(labels) == 1:
        body = counts or "Open Review to choose a poster."
        return Text(TONE_INFO, f"Ready for review: {labels[0]}", body)
    return Text(
        TONE_INFO, f"Ready for review: {len(labels)} movies", f"Movies: {titles_line(labels)}"
    )


def policy_written(labels: Sequence[str], policy: str) -> Text:
    words = f"Deploy policy: {_POLICY_WORDS.get(policy, policy)}"
    if len(labels) == 1:
        return Text(TONE_INFO, f"Poster deployed: {labels[0]}", words)
    return Text(
        TONE_INFO,
        f"Posters deployed: {len(labels)} movies",
        f"Movies: {titles_line(labels)} · {words}",
    )


TEST_TEXT = Text(TONE_INFO, "Marquee: Test message", "Sent from Settings")


def samples() -> dict[str, Text]:
    """One message an event, made by the same functions the events use: the tab's preview."""
    at = datetime(2026, 12, 15, 17, 42, tzinfo=UTC)
    five = ["Dune (2021)", "Signs (2002)", "Heat (1995)", "Arrival (2016)", "Sicario (2015)"]
    return {
        switches.EVENT_FAILED_RUN: failed_runs(["Dune (2021)"], "TMDB did not answer"),
        switches.EVENT_FAILED_WRITE: failed_write(
            "Signs (2002)", False, "The library share did not answer"
        ),
        switches.EVENT_FAILED_BACKUP: failed_backup(at),
        switches.EVENT_LOST_CONNECTION: connection_lost(KIND_RADARR, STATUS_UNREACHABLE, at),
        switches.EVENT_WORKER_STOPPED: worker_stopped(at, 2),
        switches.EVENT_READY_FOR_REVIEW: ready_for_review(five),
        switches.EVENT_POLICY_WRITE: policy_written(["Heat (1995)"], "missing"),
    }


# ── Destinations ──────────────────────────────────────────────────────────


def _cipher() -> SecretCipher:
    return SecretCipher.from_key_file()


def reveal(target: NotificationTarget) -> str:
    """The stored address. Raises ``SecretUnreadableError`` when it cannot be decrypted."""
    address = _cipher().decrypt(target.address)
    remember_secret(address)
    return address


def readable(target: NotificationTarget) -> bool:
    try:
        reveal(target)
    except SecretUnreadableError:
        return False
    return True


async def targets(session: AsyncSession) -> list[NotificationTarget]:
    return list(await session.scalars(select(NotificationTarget).order_by(NotificationTarget.id)))


async def target(session: AsyncSession, kind: str) -> NotificationTarget | None:
    return await session.scalar(select(NotificationTarget).where(NotificationTarget.kind == kind))


async def save_target(session: AsyncSession, kind: str, address: str) -> NotificationTarget:
    """Store ``kind``'s address (its shape checked again), encrypted. Commits."""
    address = client.check_address(kind, address)
    remember_secret(address)
    sealed = _cipher().encrypt(address)
    row = await target(session, kind)
    if row is None:
        row = NotificationTarget(kind=kind, address=sealed, hint=hint_of(address))
        session.add(row)
    else:
        row.address = sealed
        row.hint = hint_of(address)
        row.last_at = None
        row.last_outcome = None
    await session.commit()
    logger.info("NOTIFY | %s destination saved", kind)
    return row


async def remove_target(session: AsyncSession, kind: str) -> bool:
    """Forget ``kind``'s address and its messages, sent or not. Commits."""
    row = await target(session, kind)
    if row is None:
        return False
    await session.delete(row)
    await session.commit()
    logger.info("NOTIFY | %s destination removed", kind)
    return True


async def send_test(
    kind: str,
    address: str,
    *,
    transport: Any = None,
    proxy: ProxySettings | None = None,
) -> client.Delivery:
    """Send the test message to ``address``, through ``proxy`` (the outbound proxy) when
    no ``transport`` is given (tests give one)."""
    message = client.Message(
        "test", TEST_TEXT.tone, TEST_TEXT.title, TEST_TEXT.body, datetime.now(UTC)
    )
    return await client.send(
        kind, address, message, transport=transport or http_proxy.transport(proxy)
    )


# ── Recording ─────────────────────────────────────────────────────────────


async def record(
    session: AsyncSession,
    event: str,
    key: str,
    text: Text,
    *,
    data: dict[str, Any] | None = None,
    hold: timedelta | None = None,
) -> int:
    """Write the message for every destination, once a key; returns how many rows were
    added. Nothing with no destination or the event's switch off. Does not commit."""
    rows = await targets(session)
    if not rows or not await switches.enabled(session, event):
        return 0
    due = datetime.now(UTC) + (hold or timedelta(0))
    added = 0
    for row in rows:
        result = await session.execute(
            insert(Notification)
            .values(
                target_id=row.id,
                event=event,
                key=key,
                tone=text.tone,
                title=text.title,
                body=text.body,
                data=data or {},
                next_attempt_at=due,
            )
            .on_conflict_do_nothing(index_elements=["target_id", "key"])
        )
        added += result.rowcount or 0
    return added


async def _labels(session: AsyncSession, movie_ids: Sequence[int]) -> dict[int, str]:
    if not movie_ids:
        return {}
    rows = await session.execute(
        select(Movie.id, Movie.title, Movie.year).where(Movie.id.in_(list(movie_ids)))
    )
    return {movie_id: movie_label(title, year) for movie_id, title, year in rows}


def _movie_id(job: Job) -> int | None:
    value = (job.payload or {}).get("movie_id")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _to_review(job: Job) -> str | None:
    """What a finished run has to choose from, as a message says it: the posters it ranked, or
    an unranked run's posters and designs. None when there is nothing."""
    result = job.result if isinstance(job.result, dict) else {}

    def count(name: str) -> int:
        value = result.get(name)
        return value if isinstance(value, int) else 0

    if result.get("run_type") == RUN_UNRANKED:
        posters = count("posters")
        return f"Designs: {count('designs')} · Posters: {posters}" if posters else None
    ranked = count("ranked_total")
    return f"Ranked: {ranked}" if ranked else None


async def _in_review(session: AsyncSession, movie_ids: Sequence[int]) -> list[int]:
    if not movie_ids:
        return []
    found = set(
        await session.scalars(
            select(Movie.id).where(Movie.id.in_(list(movie_ids)), awaiting_review())
        )
    )
    return [movie_id for movie_id in movie_ids if movie_id in found]


async def _last_good_backup(session: AsyncSession) -> datetime | None:
    return await session.scalar(
        select(Job.finished_at)
        .where(Job.kind == "db_backup", Job.state == "succeeded")
        .order_by(Job.finished_at.desc())
        .limit(1)
    )


async def _policy_group(session: AsyncSession, job: Job) -> str:
    """The batch whose run queued this policy deploy, else the deploy job itself."""
    candidate_id = (job.payload or {}).get("candidate_id")
    parent = None
    if isinstance(candidate_id, int):
        parent = await session.scalar(
            select(Job.parent_id)
            .join(PosterRun, PosterRun.job_id == Job.id)
            .join(RunCandidate, RunCandidate.run_id == PosterRun.id)
            .where(RunCandidate.id == candidate_id)
        )
    return f"batch:{parent}" if parent is not None else f"job:{job.id}"


async def _policy_written(session: AsyncSession, job: Job) -> None:
    movie_id = _movie_id(job)
    if movie_id is None:
        return
    label = (await _labels(session, [movie_id])).get(movie_id)
    if label is None:
        return
    policy = await app_settings.read(session, "deploy_policy")
    group = await _policy_group(session, job)
    key = f"policy_write:{group}"
    # Join a message of the same batch that has not gone out yet, and give it another
    # minute for the next one.
    pending = list(
        await session.scalars(
            select(Notification)
            .where(Notification.key == key, Notification.state == MESSAGE_PENDING)
            # A row the sender holds is being sent: never wait for it (sending must not
            # delay a job); it then counts as gone out, and this write gets its own key.
            .with_for_update(skip_locked=True)
        )
    )
    if pending:
        for row in pending:
            labels = [*row.data.get("labels", []), label]
            text = policy_written(labels, policy)
            row.data = {**row.data, "labels": labels}
            row.title, row.body = text.title, text.body
            row.next_attempt_at = datetime.now(UTC) + POLICY_GATHER
        return
    if await session.scalar(select(Notification.id).where(Notification.key == key).limit(1)):
        key = f"policy_write:{group}:job:{job.id}"  # the batch's earlier message went out
    await record(
        session,
        switches.EVENT_POLICY_WRITE,
        key,
        policy_written([label], policy),
        data={"labels": [label]},
        hold=POLICY_GATHER,
    )


async def _job_finished(session: AsyncSession, job: Job) -> None:
    kind, state = job.kind, job.state
    if kind == "poster_run" and job.parent_id is None:
        movie_id = _movie_id(job)
        if movie_id is None:
            return
        label = (await _labels(session, [movie_id])).get(movie_id)
        if label is None:
            return
        if state == "failed":
            await record(
                session,
                switches.EVENT_FAILED_RUN,
                f"failed_run:job:{job.id}",
                failed_runs([label], reason_of(job.error)),
            )
        elif (
            state == "succeeded"
            and (counts := _to_review(job)) is not None
            and await _in_review(session, [movie_id])
        ):
            await record(
                session,
                switches.EVENT_READY_FOR_REVIEW,
                f"ready_for_review:job:{job.id}",
                ready_for_review([label], counts),
            )
    elif kind in ("poster_deploy", "poster_restore"):
        movie_id = _movie_id(job)
        if state == "failed" and movie_id is not None:
            label = (await _labels(session, [movie_id])).get(movie_id, "A movie")
            await record(
                session,
                switches.EVENT_FAILED_WRITE,
                f"failed_write:job:{job.id}",
                failed_write(label, kind == "poster_restore", reason_of(job.error)),
            )
        elif (
            state == "succeeded"
            and kind == "poster_deploy"
            and (job.payload or {}).get("initiated_by") == INITIATED_BY_POLICY
            and isinstance(job.result, dict)
            and job.result.get("outcome") == "written"
        ):
            await _policy_written(session, job)
    elif kind == "poster_recovery" and state == "failed":
        await record(
            session,
            switches.EVENT_FAILED_WRITE,
            f"failed_write:job:{job.id}",
            failed_recovery(reason_of(job.error)),
        )
    elif kind == "db_backup" and state == "failed":
        await record(
            session,
            switches.EVENT_FAILED_BACKUP,
            f"failed_backup:job:{job.id}",
            failed_backup(await _last_good_backup(session)),
        )


async def _batch_finished(session: AsyncSession, parent_id: int) -> None:
    children = list(
        await session.scalars(
            select(Job).where(Job.parent_id == parent_id, Job.kind == "poster_run").order_by(Job.id)
        )
    )
    failed_jobs = [
        (movie, job) for job in children if job.state == "failed" if (movie := _movie_id(job))
    ]
    ready_jobs = [
        (movie, counts)
        for job in children
        if job.state == "succeeded" and (counts := _to_review(job)) is not None
        if (movie := _movie_id(job))
    ]
    labels = await _labels(session, [m for m, _ in failed_jobs] + [m for m, _ in ready_jobs])
    failed_with_labels = [(labels[m], job) for m, job in failed_jobs if m in labels]
    if failed_with_labels:
        reason = reason_of(failed_with_labels[0][1].error) if len(failed_with_labels) == 1 else None
        await record(
            session,
            switches.EVENT_FAILED_RUN,
            f"failed_run:batch:{parent_id}",
            failed_runs([label for label, _ in failed_with_labels], reason),
        )
    ready_counts = dict(ready_jobs)
    in_review = await _in_review(session, [m for m, _ in ready_jobs])
    review_labels = [(m, labels[m]) for m in in_review if m in labels]
    if review_labels:
        counts = ready_counts.get(review_labels[0][0]) if len(review_labels) == 1 else None
        await record(
            session,
            switches.EVENT_READY_FOR_REVIEW,
            f"ready_for_review:batch:{parent_id}",
            ready_for_review([label for _, label in review_labels], counts),
        )


async def _guarded(session: AsyncSession, work: Callable[[], Awaitable[None]]) -> None:
    """Run a hook in a savepoint: a fault rolls back only what the hook wrote, and the job
    ends as it would have."""
    try:
        async with session.begin_nested():
            await work()
    except Exception:  # noqa: BLE001 - a notification never fails a job
        logger.exception("NOTIFY | recording an event failed; the job is not affected")


async def on_job_finished(session: AsyncSession, job: Job) -> None:
    """A job reached a final state (inside the transaction that ended it)."""
    if job.kind in (
        "poster_run",
        "poster_deploy",
        "poster_restore",
        "poster_recovery",
        "db_backup",
    ):
        await _guarded(session, lambda: _job_finished(session, job))


async def on_batch_finished(session: AsyncSession, parent_id: int) -> None:
    """A batch ended (inside the transaction that ended it)."""
    await _guarded(session, lambda: _batch_finished(session, parent_id))


# ── Sending ───────────────────────────────────────────────────────────────


async def _attempt(session: AsyncSession, row: Notification, now: datetime, transport: Any) -> None:
    destination = await session.get(NotificationTarget, row.target_id)
    if destination is None:
        await session.delete(row)
        return
    if row.created_at is not None and now - row.created_at > MAX_AGE:
        row.state, row.outcome = MESSAGE_DROPPED, "Dropped (older than 24 hours)"
        return
    try:
        address = reveal(destination)
    except SecretUnreadableError:
        row.state, row.outcome = MESSAGE_FAILED, ADDRESS_UNREADABLE
        destination.last_at, destination.last_outcome = now, ADDRESS_UNREADABLE
        return
    message = client.Message(row.event, row.tone, row.title, row.body, row.created_at or now)
    if transport is None:
        # The outbound proxy saved now, read for each message.
        transport = http_proxy.transport(await proxy_settings.current(session))
    delivery = await client.send(destination.kind, address, message, transport=transport)
    row.attempts += 1
    row.outcome = delivery.outcome
    destination.last_at = now
    if delivery.delivered:
        row.state, row.sent_at = MESSAGE_SENT, now
        destination.last_outcome = client.DELIVERED
        return
    if row.attempts >= MAX_ATTEMPTS:
        row.state = MESSAGE_FAILED
        destination.last_outcome = f"Failed after {MAX_ATTEMPTS} attempts: {delivery.outcome}"
        return
    wait = BACKOFF[min(row.attempts - 1, len(BACKOFF) - 1)]
    if delivery.retry_after is not None:
        wait = max(wait, timedelta(seconds=min(delivery.retry_after, 3600)))
    row.next_attempt_at = now + wait
    destination.last_outcome = f"Retrying: {delivery.outcome}"


async def send_due(
    sessions: async_sessionmaker[AsyncSession],
    *,
    now: Callable[[], datetime] | None = None,
    transport: Any = None,
    limit: int = 50,
) -> int:
    """Send every message that is due, one at a time, each claimed so another sender skips
    it. Returns how many were attempted."""
    clock = now or (lambda: datetime.now(UTC))
    done = 0
    while done < limit:
        async with sessions() as session:
            moment = clock()
            row = await session.scalar(
                select(Notification)
                .where(
                    Notification.state == MESSAGE_PENDING, Notification.next_attempt_at <= moment
                )
                .order_by(Notification.next_attempt_at, Notification.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if row is None:
                await session.rollback()
                return done
            row_id = row.id
            try:
                await _attempt(session, row, moment, transport)
                await session.commit()
            except Exception as exc:  # noqa: BLE001 - one bad row must not block the queue
                await session.rollback()
                await _set_aside(session, row_id, moment, type(exc).__name__)
            done += 1
    return done


async def _set_aside(session: AsyncSession, row_id: int, now: datetime, error: str) -> None:
    """Count an attempt that raised, so the row moves back in the queue (or stops) instead
    of staying first and blocking every other message. Only the error's type is logged:
    its text may hold the address."""
    logger.warning("NOTIFY | message %d: sending raised %s", row_id, error)
    row = await session.scalar(
        select(Notification).where(Notification.id == row_id).with_for_update(skip_locked=True)
    )
    if row is None or row.state != MESSAGE_PENDING:
        await session.rollback()
        return
    row.attempts += 1
    row.outcome = client.NOT_SENT
    if row.attempts >= MAX_ATTEMPTS:
        row.state = MESSAGE_FAILED
    else:
        row.next_attempt_at = now + BACKOFF[min(row.attempts - 1, len(BACKOFF) - 1)]
    await session.commit()


async def _forever(
    name: str, interval_s: float, step: Callable[[], Awaitable[Any]], first_wait_s: float = 0
) -> None:
    if first_wait_s:
        await asyncio.sleep(first_wait_s)
    while True:
        try:
            await step()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a loop that must outlive one bad pass
            logger.warning("NOTIFY | %s pass failed", name, exc_info=True)
        await asyncio.sleep(interval_s)


async def sender_loop(
    sessions: async_sessionmaker[AsyncSession], *, interval_s: float = SEND_INTERVAL_S
) -> None:
    await _forever("sender", interval_s, lambda: send_due(sessions))


# ── Watchers ──────────────────────────────────────────────────────────────


async def _watch(session: AsyncSession, name: str) -> NotificationWatch:
    await session.execute(
        insert(NotificationWatch).values(name=name, value={}).on_conflict_do_nothing()
    )
    row = await session.scalar(
        select(NotificationWatch).where(NotificationWatch.name == name).with_for_update()
    )
    assert row is not None
    return row


async def connection_checked(
    session: AsyncSession,
    kind: str,
    status: str,
    now: datetime | None = None,
    detail: str | None = None,
) -> None:
    """One check of a stored connection (or of Mediux, which has none): two failures in a
    row open its problem (one message), one success ends it (one message). The last
    outcome is kept with it. Commits."""
    now = now or datetime.now(UTC)
    watch = await _watch(session, f"connection:{kind}")
    value = dict(watch.value)
    value.update(last_status=status, last_detail=detail, checked_at=now.isoformat())
    episode = int(value.get("episode", 0))
    if status == STATUS_CONNECTED:
        if value.get("open"):
            await record(
                session,
                switches.EVENT_LOST_CONNECTION,
                f"lost_connection:{kind}:{episode}:recovered",
                connection_back(kind, now),
            )
        value.update(failures=0, open=False)
    else:
        failures = int(value.get("failures", 0)) + 1
        value["failures"] = failures
        if failures == 1:
            value["since"] = now.isoformat()
        if failures >= CONNECTION_FAILURES and not value.get("open"):
            episode += 1
            since = datetime.fromisoformat(value.get("since") or now.isoformat())
            await record(
                session,
                switches.EVENT_LOST_CONNECTION,
                f"lost_connection:{kind}:{episode}:problem",
                connection_lost(kind, status, since),
            )
            value.update(open=True, episode=episode)
    watch.value = value
    await session.commit()


async def check_connections(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Check each stored connection the lightest way and remember what it said."""
    async with sessions() as session:
        ids = [
            row.id for kind in CONNECTION_KINDS for row in await connections.rows_of(session, kind)
        ]
        await session.commit()
    for row_id in ids:
        async with sessions() as session:
            row = await session.get(Connection, row_id)
            if row is None:
                continue
            kind = row.kind
            outcome = await connections.light_check(session, row)
            status = (
                STATUS_KEY_UNREADABLE
                if outcome.detail == connections.UNREADABLE_DETAIL
                else outcome.status
            )
            await connection_checked(session, kind, status)
    async with sessions() as session:
        on = await app_settings.read(session, "provider_mediux_enabled")
        await session.commit()
    if on:
        async with sessions() as session:
            proxy = await proxy_settings.current(session)
            await session.commit()
        outcome = await check_mediux(proxy)
        async with sessions() as session:
            await connection_checked(session, "mediux", outcome[0], detail=outcome[1])


async def check_mediux(proxy: ProxySettings | None = None) -> tuple[str, str | None]:
    """Mediux's check: its ``GET /config``, and nothing per title, through ``proxy`` (the
    outbound proxy). ``(status, detail)``."""
    import httpx  # noqa: PLC0415

    from marquee.integrations.mediux import MediuxClient  # noqa: PLC0415
    from marquee.integrations.sources.base import SourceFailedError  # noqa: PLC0415

    client = MediuxClient(
        timeout=connections.TEST_TIMEOUT_S,
        retries=0,
        use_cached_config=False,
        transport=http_proxy.transport(proxy),
    )
    try:
        await client.config()
    except httpx.TimeoutException:
        return STATUS_UNREACHABLE, "No answer from Mediux within 5 s"
    except httpx.HTTPError as exc:
        connections.log_failure("Mediux", exc)
        return STATUS_UNREACHABLE, "No answer from Mediux"
    except SourceFailedError as exc:
        return "error", str(exc)[:200]
    finally:
        await client.close()
    return STATUS_CONNECTED, None


async def last_check(session: AsyncSession, kind: str) -> dict[str, Any]:
    """The last check a watch kept: ``status`` (``unchecked`` before any), ``detail``,
    ``checked_at``. Reads only."""
    row = await session.scalar(
        select(NotificationWatch).where(NotificationWatch.name == f"connection:{kind}")
    )
    value = dict(row.value) if row is not None else {}
    checked = value.get("checked_at")
    return {
        "status": value.get("last_status") or "unchecked",
        "detail": value.get("last_detail"),
        "checked_at": datetime.fromisoformat(checked) if isinstance(checked, str) else None,
    }


async def connections_loop(
    sessions: async_sessionmaker[AsyncSession], *, interval_s: float = CONNECTION_INTERVAL_S
) -> None:
    await _forever("connection check", interval_s, lambda: check_connections(sessions), 60)


class WorkerWatch:
    """The API's watch on the worker. The five minutes count from when this process first
    saw no worker, so a restart of both sends nothing; whether a "stopped" message went out
    is kept in the database, so a restart of the API never sends it twice."""

    def __init__(self) -> None:
        self.absent_since: datetime | None = None

    async def step(
        self, session: AsyncSession, *, present: bool, queued: int, now: datetime | None = None
    ) -> None:
        now = now or datetime.now(UTC)
        watch = await _watch(session, "worker")
        value = dict(watch.value)
        episode = int(value.get("episode", 0))
        if present:
            self.absent_since = None
            if value.get("open"):
                await record(
                    session,
                    switches.EVENT_WORKER_STOPPED,
                    f"worker_stopped:{episode}:recovered",
                    worker_running(now),
                )
                value["open"] = False
        else:
            if self.absent_since is None:
                self.absent_since = now
            if now - self.absent_since >= WORKER_GRACE and not value.get("open"):
                episode += 1
                await record(
                    session,
                    switches.EVENT_WORKER_STOPPED,
                    f"worker_stopped:{episode}:problem",
                    worker_stopped(self.absent_since, queued),
                )
                value.update(open=True, episode=episode)
        if value != watch.value:
            watch.value = value
        await session.commit()


async def worker_loop(
    sessions: async_sessionmaker[AsyncSession],
    status: Callable[[AsyncSession], Awaitable[tuple[bool, int]]],
    *,
    interval_s: float = WORKER_INTERVAL_S,
) -> None:
    """Once a minute: whether a worker holds the queue's lock (``status`` gives that and
    the jobs queued)."""
    watch = WorkerWatch()

    async def step() -> None:
        async with sessions() as session:
            present, queued = await status(session)
            await watch.step(session, present=present, queued=queued)

    await _forever("worker watch", interval_s, step)


async def stop_tasks(tasks: Sequence[asyncio.Task[Any]]) -> None:
    for task in tasks:
        task.cancel()
    for task in tasks:
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
