"""The worker: the one process that runs the queue (``marquee worker``).

Exactly one worker runs at a time. At start it takes a PostgreSQL advisory lock on a
connection of its own and holds it for its whole life; a second worker finds the lock taken
and exits. Since no other worker can exist, a job still ``running`` when it starts was left
by a worker that died, and is put back or failed right then: no heartbeats. Whether a
worker is alive is read from the lock (:func:`marquee.jobs.queries.worker_status`).

The same connection listens for "new job" and "cancel" notifications. The worker also polls
every few seconds, which is how it notices a ``run_after`` that has come due, and what keeps
the queue correct when a notification is missed. If that connection is lost, the lock is
gone with it, so the worker stops.

Each pass of the loop queues what the schedules say is due, claims jobs while their class
has a free slot and runs each as a task, passes cancel requests on to running jobs, and
stops the GPU child once it has waited the idle timeout for a job. Each job works in
database sessions of its own; no session is shared between tasks.

When a GPU job ends and the child holds more than the memory limit of resident memory, the
worker stops it the same way, and the next GPU job starts a new one. Both limits are the
Settings page's (``gpu_idle_seconds``, ``gpu_child_max_rss_mb``), read each time the worker
uses them, so a save applies without a restart.

When it starts, the worker finds which compute backends this host can run
(:mod:`marquee.ml.backends`) and records them for the Settings page
(:mod:`marquee.library.processor`). Each GPU job then runs on the backend the page's
Processor setting gives, read when the job starts: when the GPU child was started on
another, the child is replaced first, so a change applies from the next job without a
restart. A choice this host cannot run fails the job (the health check runs anyway, on the
CPU, and says so).

Before each job the worker reads the page's log level and sets its own logging to it; the
GPU child follows with its next job (:class:`marquee.jobs.gpu_child.GpuChild`).

The worker records whether the child is up in the one-row ``worker_gpu`` table: when it
starts (not up), and whenever the child starts or is gone (an idle stop, a replacement, a
death, the worker stopping). Only on change, never on a timer.

On SIGTERM or SIGINT the worker stops claiming, signals cancel to what is running, waits a
short while, puts what did not finish back in the queue without counting the attempt,
stops the GPU child, and exits 0.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import threading
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import psycopg
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from marquee import host_metrics
from marquee.cancellation import JobCancelledError
from marquee.config import settings
from marquee.db.engine import create_engine, create_session_factory
from marquee.db.models import Job
from marquee.jobs import queue, schedules
from marquee.jobs.gpu_child import GpuChild, describe_error, describe_for_log
from marquee.jobs.registry import (
    JobContext,
    JobError,
    JobKind,
    PermanentJobError,
    Registry,
    default_registry,
    free_classes,
    timed_out,
)
from marquee.jobs.store import CHANNEL, WORKER_LOCK_KEY
from marquee.library import app_settings, notifications, processor
from marquee.logging import detail_of, set_level, with_detail
from marquee.ml import backends
from marquee.ml.backends import Detection

logger = logging.getLogger(__name__)

APPLICATION_NAME = "marquee-worker"
POLL_S = 5.0
STOP_GRACE_S = 10.0
PROGRESS_INTERVAL_S = 1.0
CONNECT_TIMEOUT_S = 10


class WorkerAlreadyRunningError(Exception):
    """Another worker holds the lock."""


class WorkerLostLockError(Exception):
    """The connection holding the lock was lost, so this worker must stop."""


def libpq_url(url: str) -> str:
    """A SQLAlchemy URL as psycopg takes it. It holds the password: never log it."""
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


def scrub(text: str) -> str:
    for secret in settings.secret_values():
        text = text.replace(secret, "***")
    return text


def _log_detail(job: Job, exc: JobError) -> None:
    """What a job's error leaves out of its message, in the log."""
    if detail := detail_of(exc):
        logger.error("JOB | %d %s: %s", job.id, job.kind, scrub(f"{exc} ({detail})"))


class _Progress:
    """A job's progress function: writes at most about once a second, the latest value wins.

    It may be called from the event loop or from a thread a handler started.
    """

    def __init__(self, write: Callable[[tuple], Awaitable[None]]) -> None:
        self._write = write
        self._loop = asyncio.get_running_loop()
        self._latest: tuple | None = None
        self._last = 0.0
        self._timer: asyncio.TimerHandle | None = None
        self._writes: set[asyncio.Task[None]] = set()
        self._tail: asyncio.Task[None] | None = None

    def __call__(
        self, current: int | None = None, total: int | None = None, message: str | None = None
    ) -> None:
        self._loop.call_soon_threadsafe(self._set, (current, total, message))

    def _set(self, value: tuple) -> None:
        self._latest = value
        if self._timer is None:
            delay = max(0.0, self._last + PROGRESS_INTERVAL_S - time.monotonic())
            self._timer = self._loop.call_later(delay, self._flush)

    def _flush(self) -> None:
        self._timer = None
        value, self._latest = self._latest, None
        if value is None:
            return
        self._last = time.monotonic()
        task = asyncio.ensure_future(self._write_after(self._tail, value))
        self._tail = task
        self._writes.add(task)
        task.add_done_callback(self._writes.discard)

    async def _write_after(self, previous: asyncio.Task[None] | None, value: tuple) -> None:
        # Each write uses its own session; one at a time, so they commit in order and the
        # newest value is the one left in the row.
        if previous is not None:
            await asyncio.gather(previous, return_exceptions=True)
        await self._write(value)

    async def close(self) -> None:
        """Write what is pending, so the last progress is kept, and wait for the writes."""
        await asyncio.sleep(0)  # let calls already handed to the loop arrive
        if self._timer is not None:
            self._timer.cancel()
            self._flush()
        if self._writes:
            await asyncio.gather(*self._writes, return_exceptions=True)


@dataclass
class _Running:
    job_id: int
    job_class: str
    cancel: threading.Event = field(default_factory=threading.Event)
    task: asyncio.Task[None] | None = None
    asked_to_cancel: bool = False
    """Someone asked for this job to stop (as opposed to the worker stopping)."""
    stopping: bool = False


class Worker:
    def __init__(
        self,
        *,
        registry: Registry | None = None,
        database_url: str | None = None,
        schedules: Sequence[schedules.Schedule] = schedules.SCHEDULES,
        drain: bool = False,
        poll_s: float = POLL_S,
        stop_grace_s: float = STOP_GRACE_S,
        gpu_idle_s: float | None = None,
        gpu_max_rss_mb: int | None = None,
        detections: Mapping[str, Detection] | None = None,
        services: bool = False,
        manage_logging: bool = False,
    ) -> None:
        self._registry = default_registry() if registry is None else registry
        self._url = database_url or settings.database_url
        # A drain empties the queue as it is; it does not queue scheduled work.
        self._schedules = () if drain else schedules
        self._drain = drain
        # The notification sender and the connection check, beside the queue; not in a
        # drain.
        self._services = services and not drain
        # The served worker follows the page's log level; a test leaves its logging alone.
        self._manage_logging = manage_logging
        self._poll_s = poll_s
        self._stop_grace_s = stop_grace_s
        # Fixed limits for a test; otherwise the Settings page's, read when used.
        self._gpu_idle_s = gpu_idle_s
        self._gpu_max_rss_mb = gpu_max_rss_mb
        # What this host can run: given (a test), else found when the worker starts.
        self._detections = dict(detections) if detections is not None else None
        self._running: dict[int, _Running] = {}
        self._stopping = False
        self._wake: asyncio.Event | None = None
        self._gpu_lock: asyncio.Lock | None = None
        self._sessions: async_sessionmaker[AsyncSession] | None = None
        self._gpu_tail: asyncio.Task[None] | None = None
        self.gpu = GpuChild()

    def request_stop(self) -> None:
        """Stop claiming and shut down gracefully (what SIGTERM and SIGINT do)."""
        self._stopping = True
        if self._wake is not None:
            self._wake.set()

    async def run(self) -> None:
        """Run until stopped (or, with ``drain``, until nothing is runnable)."""
        self._wake = asyncio.Event()
        self._gpu_lock = asyncio.Lock()
        engine = create_engine(self._url)
        self._sessions = create_session_factory(engine)
        conn = await psycopg.AsyncConnection.connect(
            libpq_url(self._url),
            autocommit=True,
            application_name=APPLICATION_NAME,
            connect_timeout=CONNECT_TIMEOUT_S,
        )
        try:
            cursor = await conn.execute("SELECT pg_try_advisory_lock(%s)", [WORKER_LOCK_KEY])
            row = await cursor.fetchone()
            if not row or not row[0]:
                raise WorkerAlreadyRunningError("a worker is already running")
            await conn.execute(f"LISTEN {CHANNEL}")
            async with self._sessions() as session:
                orphans = await queue.recover_orphans(session)
            await self._detect_backends()
            loop = asyncio.get_running_loop()
            self.gpu.on_change = lambda up: loop.call_soon_threadsafe(self._gpu_changed, up)
            self._gpu_changed(self.gpu.alive)
            logger.info(
                "WORKER | started%s; %d orphaned job(s) recovered",
                " (drain)" if self._drain else "",
                len(orphans),
            )
            listener = asyncio.create_task(self._listen(conn))
            services = (
                [
                    asyncio.create_task(notifications.sender_loop(self._sessions)),
                    asyncio.create_task(notifications.connections_loop(self._sessions)),
                ]
                if self._services
                else []
            )
            try:
                await self._loop(listener)
            finally:
                await notifications.stop_tasks(services)
                listener.cancel()
                with contextlib.suppress(asyncio.CancelledError, psycopg.Error):
                    await listener
                await self._shutdown()
                await asyncio.sleep(0)  # let a change the stop reported arrive
                self.gpu.on_change = None
                if self._gpu_tail is not None:
                    await asyncio.gather(self._gpu_tail, return_exceptions=True)
        finally:
            await conn.close()
            await engine.dispose()
        logger.info("WORKER | stopped")

    def _gpu_changed(self, up: bool) -> None:
        """Record the GPU child's state, in the order the changes happened (on the loop)."""
        self._gpu_tail = asyncio.ensure_future(self._write_gpu_state(self._gpu_tail, up))

    async def _write_gpu_state(self, previous: asyncio.Task[None] | None, up: bool) -> None:
        if previous is not None:
            await asyncio.gather(previous, return_exceptions=True)
        assert self._sessions is not None
        try:
            async with self._sessions() as session:
                await queue.record_gpu_state(session, up)
        except (SQLAlchemyError, OSError) as exc:
            logger.warning("GPU | state not recorded: %s", scrub(describe_for_log(exc)))

    async def _listen(self, conn: psycopg.AsyncConnection) -> None:
        assert self._wake is not None
        async for _ in conn.notifies():
            self._wake.set()

    async def _loop(self, listener: asyncio.Task[None]) -> None:
        assert self._wake is not None
        while not self._stopping:
            if listener.done():
                cause = None if listener.cancelled() else listener.exception()
                raise WorkerLostLockError("the worker's lock connection was lost") from cause
            # A drain ends only after a pass that began with nothing running, claimed
            # nothing, and ended with nothing running. A job that finishes during the pass
            # may have held the only slot of its class while the claim ran, so the queue
            # can still hold work; it sets the wake event, so the next pass comes at once.
            busy = bool(self._running)
            claimed = 0
            try:
                await self._run_schedules()
                claimed = await self._claim()
                await self._pass_cancels()
                await self._stop_idle_gpu()
            except (SQLAlchemyError, OSError) as exc:
                logger.warning("WORKER | database unavailable: %s", scrub(describe_for_log(exc)))
            else:
                if self._drain and not busy and not claimed and not self._running:
                    return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self._poll_s)
            self._wake.clear()

    async def _run_schedules(self) -> None:
        if not self._schedules:
            return
        assert self._sessions is not None
        async with self._sessions() as session:
            await schedules.run_due(session, self._schedules, self._registry)

    async def _claim(self) -> int:
        assert self._sessions is not None
        claimed = 0
        while not self._stopping:
            classes = free_classes(Counter(r.job_class for r in self._running.values()))
            if not classes:
                break
            async with self._sessions() as session:
                job = await queue.claim(session, classes)
            if job is None:
                break
            entry = _Running(job.id, job.job_class)
            self._running[job.id] = entry
            entry.task = asyncio.create_task(self._run_job(job, entry), name=f"job-{job.id}")
            claimed += 1
        return claimed

    async def _pass_cancels(self) -> None:
        assert self._sessions is not None
        waiting = [r.job_id for r in self._running.values() if not r.asked_to_cancel]
        if not waiting:
            return
        async with self._sessions() as session:
            asked = await queue.cancels_requested(session, waiting)
        for job_id in asked:
            entry = self._running.get(job_id)
            if entry is not None:
                logger.info("JOB | %d asked to cancel", job_id)
                entry.asked_to_cancel = True
                entry.cancel.set()

    async def _detect_backends(self) -> None:
        """Find the backends this host can run and record them for the Settings page."""
        if self._detections is None:
            self._detections = await asyncio.to_thread(backends.detect_all)
        for name, found in self._detections.items():
            logger.info(
                "WORKER | processor %s: %s (%s)",
                name,
                "usable" if found.usable else "not usable",
                found.reason,
            )
        assert self._sessions is not None
        try:
            async with self._sessions() as session:
                await processor.record_detection(session, self._detections)
        except (SQLAlchemyError, OSError) as exc:
            logger.warning("WORKER | processor detection not recorded: %s", describe_for_log(exc))

    async def _job_backend(self, kind: JobKind) -> str:
        """The backend a GPU job runs on: the Processor setting, read now, against what this
        worker found. A choice this host cannot run fails the job, unless the kind runs
        anyway (on the CPU) to report it."""
        choice = await self._setting(processor.KEY)
        selection = backends.select(choice, self._detections)
        if selection.error is not None and kind.needs_usable_processor:
            raise PermanentJobError(selection.error)
        return selection.backend.name

    async def _setting(self, key: str) -> Any:
        assert self._sessions is not None
        async with self._sessions() as session:
            value = await app_settings.read(session, key)
            await session.commit()
        return value

    async def _apply_log_level(self) -> None:
        """Set this process's logging, and the GPU child's from its next job, to the page's
        log level. A database that does not answer leaves both as they are."""
        if not self._manage_logging:
            return
        try:
            level = await self._setting("log_level")
        except (SQLAlchemyError, OSError) as exc:
            logger.warning("WORKER | log level not read: %s", scrub(describe_for_log(exc)))
            return
        set_level(level)
        self.gpu.log_level = level

    async def _stop_idle_gpu(self) -> None:
        assert self._gpu_lock is not None
        idle = self.gpu.idle_seconds()
        if idle is None or self._gpu_lock.locked():
            return
        limit = (
            self._gpu_idle_s
            if self._gpu_idle_s is not None
            else await self._setting("gpu_idle_seconds")
        )
        if idle < limit:
            return
        async with self._gpu_lock:
            logger.info("GPU | idle for %.0f s; stopping the child", idle)
            await asyncio.to_thread(self.gpu.stop)

    async def _replace_grown_gpu(self) -> None:
        """After a GPU job: stop the child if it has grown past the memory limit.

        It runs while the finished job still holds the gpu class's one slot, so no other
        GPU job can be in the child; the next one starts a new child.
        """
        assert self._gpu_lock is not None
        pid = self.gpu.pid
        if pid is None or self.gpu.idle_seconds() is None:
            return
        try:
            limit_mb = (
                self._gpu_max_rss_mb
                if self._gpu_max_rss_mb is not None
                else await self._setting("gpu_child_max_rss_mb")
            )
        except (SQLAlchemyError, OSError) as exc:
            logger.warning("GPU | memory limit not read: %s", scrub(describe_for_log(exc)))
            return
        if limit_mb <= 0:
            return
        rss = await asyncio.to_thread(host_metrics.process_rss_bytes, pid)
        if rss is None or rss <= limit_mb * 1024 * 1024:
            return
        async with self._gpu_lock:
            if self.gpu.pid != pid or self.gpu.idle_seconds() is None:
                return
            logger.info(
                "GPU | child process %d holds %.0f MiB, over the memory limit (%d MiB); "
                "replacing it",
                pid,
                rss / (1024 * 1024),
                limit_mb,
            )
            await asyncio.to_thread(self.gpu.stop)

    async def _run_job(self, job: Job, entry: _Running) -> None:
        kind = self._registry.get(job.kind)
        await self._apply_log_level()
        progress = _Progress(lambda value: self._record_progress(job.id, value))
        started = time.monotonic()
        timeout = asyncio.timeout(kind.timeout_s if kind else None)
        try:
            if kind is None:
                raise PermanentJobError("Unknown job type", f"no kind {job.kind!r} is registered")
            context = JobContext(
                job.id, dict(job.payload), entry.cancel, progress, timeout_s=kind.timeout_s
            )
            backend = await self._job_backend(kind) if kind.job_class == "gpu" else None
            if kind.job_class == "gpu" and kind.handler is not None:
                context = replace(context, gpu_runner=self._gpu_runner(context, backend))
            async with timeout:
                result = await self._handle(kind, context, backend)
            outcome: tuple = ("succeed", result)
        except asyncio.CancelledError:
            # The worker is stopping and gave up waiting; it requeues this job itself.
            await progress.close()
            self._running.pop(job.id, None)
            raise
        except TimeoutError as exc:
            if not timeout.expired():
                logger.error("JOB | %d %s: %s", job.id, job.kind, scrub(describe_for_log(exc)))
                outcome = ("fail", describe_error(exc), False)
            else:
                entry.cancel.set()
                outcome = ("fail", timed_out(kind.timeout_s), False)  # type: ignore[union-attr]
        except JobCancelledError as exc:
            requeue = entry.stopping and not entry.asked_to_cancel
            outcome = ("requeue",) if requeue else ("cancelled", str(exc) or "Canceled")
        except PermanentJobError as exc:
            _log_detail(job, exc)
            outcome = ("fail", describe_error(exc), True)
        except Exception as exc:  # noqa: BLE001 - the boundary: any failure fails the attempt
            if isinstance(exc, JobError):  # its message says what happened
                _log_detail(job, exc)
            else:
                logger.exception("JOB | %d %s raised", job.id, job.kind)
            outcome = ("fail", describe_error(exc), False)
        await progress.close()
        try:
            await self._record(job, outcome, time.monotonic() - started)
        except (SQLAlchemyError, OSError) as exc:
            # The row stays running; the next worker start recovers it as an orphan.
            logger.error("JOB | %d outcome not recorded: %s", job.id, scrub(describe_for_log(exc)))
        finally:
            try:
                if kind is not None and kind.job_class == "gpu":
                    await self._replace_grown_gpu()
            finally:
                self._running.pop(job.id, None)
                if self._wake is not None:
                    self._wake.set()

    async def _handle(self, kind: JobKind, context: JobContext, backend: str | None) -> Any:
        if kind.gpu_function is None:
            assert kind.handler is not None
            return await kind.handler(context)
        return await self._in_child(kind.gpu_function, context.payload, context, backend)

    async def _in_child(
        self, function: str, payload: dict[str, Any], context: JobContext, backend: str | None
    ) -> Any:
        assert self._gpu_lock is not None
        async with self._gpu_lock:
            return await self.gpu.run(
                function, payload, context.cancel, context.progress, backend=backend
            )

    def _gpu_runner(
        self, context: JobContext, backend: str | None
    ) -> Callable[[str, dict[str, Any]], Awaitable[Any]]:
        """What ``ctx.gpu`` calls for a gpu kind's handler: this job's own cancel, progress,
        and backend."""

        async def run(function: str, payload: dict[str, Any]) -> Any:
            return await self._in_child(function, payload, context, backend)

        return run

    async def _record(self, job: Job, outcome: tuple, seconds: float) -> None:
        assert self._sessions is not None
        async with self._sessions() as session:
            if outcome[0] == "succeed":
                try:
                    await queue.succeed(session, job.id, outcome[1])
                    state = "succeeded"
                except ValueError as exc:
                    await session.rollback()
                    logger.error("JOB | %d %s: %s", job.id, job.kind, scrub(with_detail(exc)))
                    state = await queue.fail(session, job.id, str(exc), permanent=True)
            elif outcome[0] == "fail":
                state = await queue.fail(session, job.id, scrub(outcome[1]), permanent=outcome[2])
            elif outcome[0] == "cancelled":
                await queue.mark_cancelled(session, job.id, scrub(outcome[1]))
                state = "cancelled"
            else:
                await queue.requeue(session, [job.id])
                state = "requeued"
        detail = f": {scrub(outcome[1])}" if outcome[0] == "fail" else ""
        logger.info("JOB | %d %s %s after %.1f s%s", job.id, job.kind, state, seconds, detail)

    async def _record_progress(self, job_id: int, value: tuple) -> None:
        assert self._sessions is not None
        current, total, message = value
        try:
            async with self._sessions() as session:
                await queue.record_progress(session, job_id, current, total, message)
        except (SQLAlchemyError, OSError, ValueError) as exc:
            logger.warning("JOB | %d progress not recorded: %s", job_id, describe_for_log(exc))

    async def _shutdown(self) -> None:
        running = list(self._running.values())
        if running:
            logger.info("WORKER | stopping; signalling cancel to %d job(s)", len(running))
            for entry in running:
                entry.stopping = True
                entry.cancel.set()
            tasks = [entry.task for entry in running if entry.task is not None]
            _, pending = await asyncio.wait(tasks, timeout=self._stop_grace_s)
            unfinished = [entry.job_id for entry in running if entry.task in pending]
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if unfinished and self._sessions is not None:
                async with self._sessions() as session:
                    await queue.requeue(session, unfinished)
                logger.info("WORKER | put back %d unfinished job(s)", len(unfinished))
        await asyncio.to_thread(self.gpu.stop)


async def serve(worker: Worker) -> None:
    """Run ``worker`` with SIGTERM and SIGINT wired to a graceful stop."""
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, worker.request_stop)
    try:
        await worker.run()
    finally:
        for signum in (signal.SIGTERM, signal.SIGINT):
            loop.remove_signal_handler(signum)
