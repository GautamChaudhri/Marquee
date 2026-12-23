"""Retention, rule by rule, against the test database and a data folder in tmp_path: for
each rule, what goes and what stays. The tests give the code its time; nothing waits."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee.artwork import runs
from marquee.config import settings
from marquee.db.engine import create_session_factory
from marquee.db.models import Deployment, Job, JobEvent, JobSchedule, Movie, PosterRun, RunCandidate
from marquee.db.models.evaluation import Evaluation, EvaluationResult
from marquee.db.models.residual import ResidualTraining
from marquee.db.models.taste import PreferenceEvent, TasteProfile
from marquee.logging import detail_of
from marquee.maintenance import retention

pytestmark = pytest.mark.db

NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(days=100)
RECENT = NOW - timedelta(days=10)
SHA = "a" * 64


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    folder = tmp_path / "data"
    folder.mkdir()
    movies = tmp_path / "movies"
    movies.mkdir()
    monkeypatch.setattr(settings, "DATA_DIR", folder)
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [movies])
    monkeypatch.setattr(settings, "RETENTION_DAYS", 90)
    yield folder


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


def _file(path: Path, when: datetime, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (when.timestamp(), when.timestamp()))
    return path


def _folder(path: Path, when: datetime, files: dict[str, bytes] | None = None) -> Path:
    for name, content in (files or {"a.jpg": b"jpeg"}).items():
        _file(path / name, when, content)
    os.utime(path, (when.timestamp(), when.timestamp()))
    return path


async def _plan(sessions: async_sessionmaker[AsyncSession]) -> retention.Report:
    async with sessions() as session:
        return await retention.plan(session, now=NOW)


async def _run(
    sessions: async_sessionmaker[AsyncSession], dry_run: bool = False
) -> retention.Report:
    async with sessions() as session:
        return await retention.run(session, now=NOW, dry_run=dry_run)


def _names(report: retention.Report, rule: str) -> list[str]:
    return [item.name for item in report.items if item.rule == rule]


async def _movie(session: AsyncSession, radarr_id: int) -> int:
    movie = Movie(
        radarr_id=radarr_id,
        title=f"Movie {radarr_id}",
        sort_title=f"movie {radarr_id}",
        has_file=True,
        is_present=True,
        radarr_path=f"/r/Movie {radarr_id}",
        last_seen_at=NOW,
    )
    session.add(movie)
    await session.flush()
    return movie.id


async def _job(
    session: AsyncSession,
    *,
    state: str = "succeeded",
    finished: datetime | None = OLD,
    parent: int | None = None,
    kind: str = "library_sync",
    job_class: str = "network",
    payload: dict[str, Any] | None = None,
) -> int:
    job = Job(
        kind=kind,
        job_class=job_class,
        state=state,
        finished_at=finished if state in retention.FINISHED else None,
        parent_id=parent,
        payload=payload or {},
    )
    session.add(job)
    await session.flush()
    session.add(JobEvent(job_id=job.id, type="queued"))
    await session.flush()
    return job.id


async def _run_row(
    session: AsyncSession,
    movie_id: int,
    *,
    when: datetime = OLD,
    state: str = "completed",
    masked: bool = False,
    candidates: int = 2,
) -> tuple[int, str]:
    run_id = await session.scalar(
        select(func.nextval(func.pg_get_serial_sequence("poster_runs", "id")))
    )
    folder = f"{run_id:08d}-movie-{movie_id}"
    session.add(
        PosterRun(
            id=run_id,
            movie_id=movie_id,
            state=state,
            run_folder=folder,
            started_at=when,
            finished_at=when if state != "running" else None,
            masked=masked,
        )
    )
    await session.flush()
    for n in range(candidates):
        session.add(RunCandidate(run_id=run_id, source_file=f"c{n}.jpg"))
    await session.flush()
    _folder(settings.runs_dir / folder, when)
    return int(run_id), folder  # type: ignore[arg-type]


async def _answer(
    session: AsyncSession,
    movie_id: int,
    run_id: int,
    when: datetime,
    key: str,
    action: str = "approval",
    revokes: int | None = None,
) -> int:
    """An answer on a run (or, with ``revokes``, a revoke of one), recorded at ``when``."""
    event = PreferenceEvent(
        movie_id=movie_id,
        run_id=run_id,
        action="revoke" if revokes is not None else action,
        revokes_event_id=revokes,
        exposed=[],
        context={},
        idempotency_key=key,
        created_at=when,
    )
    session.add(event)
    await session.flush()
    return event.id


# ── Where it may run ──────────────────────────────────────────────────────


def test_it_refuses_when_the_data_folder_and_a_movie_root_overlap(tmp_path: Path) -> None:
    library = tmp_path / "movies"
    (library / "data").mkdir(parents=True)
    with pytest.raises(
        retention.RetentionRefusedError, match="data folder is inside a library folder"
    ) as inside:
        retention.check_folders(library / "data", [library])
    # The page names no folder; the log does.
    assert str(library) not in str(inside.value)
    assert detail_of(inside.value).endswith(f"inside the library folder {library}")
    with pytest.raises(
        retention.RetentionRefusedError, match="library folder is inside the data folder"
    ) as around:
        retention.check_folders(tmp_path, [library])
    assert str(library) in detail_of(around.value)
    with pytest.raises(retention.RetentionRefusedError, match="^Data folder unreadable") as gone:
        retention.check_folders(tmp_path / "gone", [library])
    assert str(tmp_path / "gone") in detail_of(gone.value)
    assert "No such file" in detail_of(gone.value)
    with pytest.raises(
        retention.RetentionRefusedError, match="data folder is inside a library folder"
    ):
        retention.check_folders(library, [library])
    assert retention.check_folders(library / "data", [tmp_path / "other"]) == library / "data"


async def test_a_refusal_deletes_nothing(
    data: Path, sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    old = _file(data / "cache" / "thumbs" / "x-320.jpg", OLD)
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [data.parent])
    with pytest.raises(retention.RetentionRefusedError):
        await _run(sessions)
    assert old.exists()


# ── Jobs ──────────────────────────────────────────────────────────────────


async def test_finished_jobs_go_with_their_events_after_the_retention_days(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        gone = [await _job(session, state=s) for s in ("succeeded", "failed", "cancelled")]
        recent = await _job(session, finished=RECENT)
        queued = await _job(session, state="queued")
        running = await _job(session, state="running")
        whole = await _job(session, kind="batch", job_class="batch")
        children = [await _job(session, parent=whole) for _ in range(2)]
        split = await _job(session, kind="batch", job_class="batch")
        old_child = await _job(session, parent=split)
        new_child = await _job(session, parent=split, finished=RECENT)
        evaluation_batch = await _job(session, kind="batch", job_class="batch")
        evaluation_child = await _job(session, parent=evaluation_batch)
        session.add(
            Evaluation(
                job_id=evaluation_batch, profile_sha256=SHA, scorer="weighted", movies=1, queued=1
            )
        )
        last_sync = await _job(session)
        session.add(JobSchedule(name="library_sync", next_due_at=NOW, last_job_id=last_sync))
        await session.commit()

    report = await _run(sessions)

    assert _names(report, "jobs") == [f"job {i}" for i in sorted([*gone, whole])]
    whole_item = next(item for item in report.items if item.name == f"job {whole}")
    assert whole_item.rows == 1 + 2 + 3  # the batch, its two children, three events
    async with sessions() as session:
        left = set(await session.scalars(select(Job.id)))
        events = set(await session.scalars(select(JobEvent.job_id)))
    kept = {
        recent,
        queued,
        running,
        split,
        old_child,
        new_child,
        evaluation_batch,
        evaluation_child,
        last_sync,
    }
    assert left == kept
    assert events == kept
    assert not set(children) & left


async def test_a_job_a_deployment_names_goes_and_the_deployment_stays(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        movie = await _movie(session, 1)
        job = await _job(session, kind="poster_deploy", job_class="media_write")
        session.add(
            Deployment(
                movie_id=movie,
                artwork_kind="poster",
                action="deploy",
                initiated_by="owner",
                job_id=job,
                file_name="poster.jpg",
                new_sha256=SHA,
                new_size_bytes=1,
            )
        )
        await session.commit()

    await _run(sessions)

    async with sessions() as session:
        deployment = await session.scalar(select(Deployment))
    assert deployment is not None and deployment.job_id is None


# ── Runs ──────────────────────────────────────────────────────────────────


async def test_runs_an_answer_replaced_go_whatever_names_them(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    """Every run of the product loop older than an answered run of its movie goes, at any
    age and whatever names it; the events and deployments that named one keep their rows."""
    async with sessions() as session:
        movie = await _movie(session, 1)
        other = await _movie(session, 2)
        stale, stale_folder = await _run_row(session, movie, when=OLD)
        deployed, _ = await _run_row(session, movie, when=OLD)
        answered_old, _ = await _run_row(session, movie, when=RECENT)
        failed, _ = await _run_row(session, movie, when=NOW, state="failed")
        newest, _ = await _run_row(session, movie, when=NOW)
        later, _ = await _run_row(session, movie, when=NOW, state="cancelled")
        other_old, _ = await _run_row(session, other, state="cancelled", when=OLD)
        other_new, _ = await _run_row(session, other, when=OLD)
        session.add(
            Deployment(
                movie_id=movie,
                artwork_kind="poster",
                action="deploy",
                initiated_by="owner",
                run_id=deployed,
                file_name="poster.jpg",
                new_sha256=SHA,
                new_size_bytes=1,
            )
        )
        old_event = await _answer(session, movie, answered_old, RECENT, "answer-1")
        await _answer(session, movie, newest, NOW, "answer-2")
        await session.commit()

    planned = await _plan(sessions)
    report = await _run(sessions)

    gone = [stale, deployed, answered_old, failed]
    assert [int(n.split()[1]) for n in _names(planned, "runs")] == gone
    assert _names(report, "runs") == _names(planned, "runs")
    item = next(i for i in report.items if i.name.startswith(f"run {stale} "))
    assert (item.rows, item.size_bytes) == (3, 4)
    assert not (settings.runs_dir / stale_folder).exists()
    async with sessions() as session:
        left = set(await session.scalars(select(PosterRun.id)))
        candidates = set(await session.scalars(select(RunCandidate.run_id)))
        deployment_run = await session.scalar(select(Deployment.run_id))
        event_run = await session.scalar(
            select(PreferenceEvent.run_id).where(PreferenceEvent.id == old_event)
        )
    # A newer run than the answered one stays, and a movie with no answer keeps every run.
    assert left == {newest, later, other_old, other_new}
    assert candidates == left
    assert deployment_run is None and event_run is None
    for run_id in left:
        assert any(p.name.startswith(f"{run_id:08d}-") for p in settings.runs_dir.iterdir())
    assert (await _run(sessions)).items == []


async def test_a_run_a_deploy_still_needs_stays_until_the_deploy_ends(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        movie = await _movie(session, 1)
        needed, _ = await _run_row(session, movie)
        answered, _ = await _run_row(session, movie, when=RECENT)
        await _answer(session, movie, answered, RECENT, "answer-1")
        candidate = await session.scalar(
            select(RunCandidate.id).where(RunCandidate.run_id == needed).limit(1)
        )
        deploy = await _job(
            session,
            state="queued",
            kind="poster_deploy",
            job_class="media_write",
            payload={"candidate_id": candidate, "movie_id": movie, "initiated_by": "owner"},
        )
        lone = await _movie(session, 2)
        older, _ = await _run_row(session, lone)
        unanswered, _ = await _run_row(session, lone, when=RECENT)
        await session.commit()

    first = await _run(sessions)
    assert _names(first, "runs") == []

    async with sessions() as session:
        await session.execute(
            text("update jobs set state = 'succeeded', finished_at = now() where id = :j"),
            {"j": deploy},
        )
        await session.commit()
    second = await _run(sessions)

    assert [int(n.split()[1]) for n in _names(second, "runs")] == [needed]
    async with sessions() as session:
        assert set(await session.scalars(select(PosterRun.id))) == {
            answered,
            older,
            unanswered,
        }


async def test_a_running_run_and_a_movies_newest_runs_stay_however_old(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        movie = await _movie(session, 1)
        completed, _ = await _run_row(session, movie)
        running, _ = await _run_row(session, movie, state="running")
        await session.commit()

    report = await _run(sessions)

    assert _names(report, "runs") == []
    async with sessions() as session:
        assert set(await session.scalars(select(PosterRun.id))) == {completed, running}


async def test_masked_runs_stay_while_their_evaluation_is_the_newest(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        movie = await _movie(session, 1)
        product, _ = await _run_row(session, movie)
        older_masked, _ = await _run_row(session, movie, masked=True)
        current_masked, _ = await _run_row(session, movie, masked=True)
        batches = [await _job(session, kind="batch", job_class="batch") for _ in range(2)]
        evaluations = []
        for batch, run_id in zip(batches, (older_masked, current_masked), strict=True):
            evaluation = Evaluation(
                job_id=batch, profile_sha256=SHA, scorer="weighted", movies=1, queued=1
            )
            session.add(evaluation)
            await session.flush()
            session.add(
                EvaluationResult(
                    evaluation_id=evaluation.id, movie_id=movie, run_id=run_id, outcome="failed"
                )
            )
            evaluations.append(evaluation.id)
        await session.commit()

    report = await _run(sessions)

    assert [int(n.split()[1]) for n in _names(report, "runs")] == [older_masked]
    async with sessions() as session:
        assert set(await session.scalars(select(PosterRun.id))) == {product, current_masked}
        results = dict(
            (
                await session.execute(
                    select(EvaluationResult.evaluation_id, EvaluationResult.run_id)
                )
            ).all()
        )
    # The older evaluation keeps its result row; only its link to the run is gone.
    assert results == {evaluations[0]: None, evaluations[1]: current_masked}


# ── Folders and files ─────────────────────────────────────────────────────


async def test_run_folders_with_no_run_go_after_a_week(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    runs_dir = settings.runs_dir
    orphan = _folder(runs_dir / "20261123T181115Z-die-hard", NOW - timedelta(days=8))
    fresh = _folder(runs_dir / "20261124T002257Z-die-hard", NOW - timedelta(days=6))
    # Old, but one file inside was touched three days ago: the folder counts as touched.
    touched = _folder(runs_dir / "20261120T000000Z-heat", NOW - timedelta(days=30))
    _file(touched / "1-candidates" / "late.jpg", NOW - timedelta(days=3))
    loose = _file(runs_dir / "notes.txt", OLD)
    (runs_dir / "a-link").symlink_to(data.parent)
    async with sessions() as session:
        movie = await _movie(session, 1)
        _, named = await _run_row(session, movie)  # the movie's newest: its folder stays
        await session.commit()

    report = await _run(sessions)

    assert _names(report, "run_folders") == ["runs/20261123T181115Z-die-hard"]
    assert not orphan.exists()
    assert fresh.exists() and touched.exists() and loose.exists() and (runs_dir / named).exists()
    assert (runs_dir / "a-link").is_symlink() and data.parent.exists()
    assert any("runs/a-link is a link" in note for note in report.kept)


async def test_caches_go_when_untouched_long_enough(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    cache = data / "cache"
    thumbs = [
        _file(cache / "thumbs" / f"{d}-320.jpg", NOW - timedelta(days=d), b"thumb")
        for d in (31, 29)
    ]
    embeddings = [
        _file(cache / "embeddings" / "clip-vit-b-32" / f"{d}.npz", NOW - timedelta(days=d))
        for d in (91, 89)
    ]
    kernel = _file(cache / "cuda-jit" / "ComputeCache" / "index", OLD)

    report = await _run(sessions)

    assert _names(report, "thumbnails") == ["cache/thumbs/31-320.jpg"]
    assert _names(report, "embeddings") == ["cache/embeddings/clip-vit-b-32/91.npz"]
    assert report.totals()["thumbnails"] == {"count": 1, "bytes": 5, "rows": 0}
    assert [p.exists() for p in thumbs] == [False, True]
    assert [p.exists() for p in embeddings] == [False, True]
    assert kernel.exists()


async def test_a_cache_file_deleted_while_the_plan_looks_at_it_is_no_error(
    data: Path, sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process (a thumbnail request, a rebuild's own clean-up) deletes a file between
    the plan listing it and reading its size."""
    cache = data / "cache"
    gone_thumb = _file(cache / "thumbs" / "gone-320.jpg", OLD, b"thumb")
    kept_thumb = _file(cache / "thumbs" / "kept-320.jpg", OLD, b"thumb")
    profiles = data / "ml" / "profiles"
    gone_copy = _file(profiles / f"{1:064x}.npz", OLD, b"profile")
    _file(profiles / f"{2:064x}.npz", OLD, b"profile")

    real_lstat, real_scandir = os.lstat, os.scandir

    def lstat_then_delete(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        info = real_lstat(path, *args, **kwargs)
        if Path(path) == gone_thumb and gone_thumb.exists():
            gone_thumb.unlink()
        return info

    class Listing:
        """What os.scandir gives: an iterator that is also a context manager."""

        def __init__(self, entries: list[os.DirEntry[str]]) -> None:
            self._entries = iter(entries)

        def __iter__(self) -> Listing:
            return self

        def __next__(self) -> os.DirEntry[str]:
            return next(self._entries)

        def __enter__(self) -> Listing:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

    def scandir_then_delete(path: Any = ".") -> Listing:
        entries = list(real_scandir(path))
        if Path(path) == profiles and gone_copy.exists():
            gone_copy.unlink()
        return Listing(entries)

    monkeypatch.setattr(retention.os, "lstat", lstat_then_delete)
    monkeypatch.setattr(retention.os, "scandir", scandir_then_delete)

    report = await _plan(sessions)

    assert not gone_thumb.exists() and not gone_copy.exists()
    # A file looked at before it went is listed with the size it had; one gone before its
    # size was read is left out. Everything else is planned as usual.
    assert "cache/thumbs/kept-320.jpg" in _names(report, "thumbnails")
    assert _names(report, "profiles") == [f"ml/profiles/{2:064x}.npz"]
    assert kept_thumb.exists()


async def test_leftovers_go_after_a_day_unless_a_job_still_owns_them(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    day_old = NOW - timedelta(hours=25)
    async with sessions() as session:
        finished = await _job(session, kind="poster_deploy", job_class="media_write")
        waiting = await _job(session, kind="poster_deploy", job_class="media_write", state="queued")
        session.add(
            ResidualTraining(
                profile_sha256=SHA,
                outcome="activate",
                subjects=1,
                pairs=1,
                events=1,
                evidence_digest=SHA,
                report={},
                artifact_sha256="b" * 64,
                file_name="b" * 64 + ".npz",
            )
        )
        await session.commit()
    cache = data / "cache"
    gone = [
        _file(cache / "deploys" / f"{finished}.jpg", day_old),
        _file(cache / "deploys" / f"{finished}.json", day_old),
        _file(cache / "deploys" / f".{finished}.json.part", day_old),
        _folder(cache / "taste-build" / "123", day_old, {"staged/a.png": b"png"}),
        _file(cache / "blind-profiles" / f"{SHA}-7.npz", day_old),
        _folder(cache / "sources" / "00000042", day_old, {"fanart-7.jpg": b"jpg"}),
        _file(data / "backups" / "db" / ".marquee-dump-abc", day_old),
        _file(data / "ml" / "profiles" / f".{SHA}.npz.part", day_old),
        _file(data / "ml" / "residuals" / f".pending-{'b' * 64}.json", day_old),
    ]
    stays = [
        _file(cache / "deploys" / f"{waiting}.jpg", day_old),  # its job is still queued
        _file(cache / "deploys" / "999.jpg", NOW - timedelta(hours=23)),  # not a day old
        _file(data / "ml" / "residuals" / f".pending-{'c' * 64}.json", OLD),  # not recorded
        _file(data / "backups" / "db" / "marquee-20261101T000000Z-0007.dump", OLD),
        _file(data / "backups" / "db" / "manual-20261101T000000Z-0006.dump", OLD),
    ]

    planned = await _plan(sessions)
    report = await _run(sessions)

    assert _names(report, "leftovers") == _names(planned, "leftovers")
    assert sorted(_names(report, "leftovers")) == sorted(
        p.relative_to(data).as_posix() for p in gone
    )
    assert not any(p.exists() for p in gone)
    assert all(p.exists() for p in stays)
    assert any(f"deploys/{waiting}.jpg is kept: a queued or running job" in n for n in report.kept)
    assert any(
        f".pending-{'c' * 64}.json is kept: the next taste rebuild" in n for n in report.kept
    )


async def test_old_profile_and_residual_copies_beyond_the_newest_twenty_go(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    profiles = data / "ml" / "profiles"
    residuals = data / "ml" / "residuals"
    async with sessions() as session:
        for n in range(24):
            sha = f"{n:064x}"
            session.add(
                TasteProfile(
                    sha256=sha,
                    revision=SHA,
                    source="seed" if n == 0 else "rebuild",
                    positives=1,
                    negatives=0,
                    positive_movie_ids=[],
                    file_name=f"{sha}.npz",
                    is_active=n == 1,
                )
            )
            _file(profiles / f"{sha}.npz", OLD, b"profile")
            artifact = f"{n + 100:064x}"
            session.add(
                ResidualTraining(
                    profile_sha256=SHA,
                    outcome="activate",
                    subjects=1,
                    pairs=1,
                    events=1,
                    evidence_digest=SHA,
                    report={},
                    artifact_sha256=artifact,
                    file_name=f"{artifact}.npz",
                    is_active=n == 2,
                )
            )
            _file(residuals / f"{artifact}.npz", OLD, b"artifact")
            await session.flush()
        await session.commit()
    # A pending record names the oldest artifact: it stays.
    _file(residuals / f".pending-{100:064x}.json", NOW)
    _file(profiles / "notes.txt", OLD)

    report = await _run(sessions)

    # Newest 20 are ids 5..24 (n 4..23); the seed (n 0) and the active one (n 1) stay.
    assert _names(report, "profiles") == [f"ml/profiles/{n:064x}.npz" for n in (2, 3)]
    # Residuals: n 4..23 newest, n 2 active, n 0 named by a pending record.
    assert _names(report, "residuals") == [f"ml/residuals/{n + 100:064x}.npz" for n in (1, 3)]
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(TasteProfile)) == 24
    assert (profiles / "notes.txt").exists()


# ── What is never deleted, and the dry run ────────────────────────────────


async def test_what_is_never_deleted_stays_however_old(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    never = [
        _file(data / "backups" / "posters" / "516" / f"{SHA}.jpg", OLD),
        _file(data / "backups" / "posters" / "516" / ".backup-abc", OLD),
        _file(data / "backups" / "db" / "pre-restore-20261101T000000Z.dump", OLD),
        _file(data / "ml" / "exemplars" / f"{SHA}.png", OLD),
        _file(data / "ml" / "exemplars" / f".{SHA}.png.part", OLD),
        _file(data / "ml" / "seed" / "Heat (1995).png", OLD),
        _file(data / "ml" / "taste_profile.clip-vit-b-32.npz", OLD),
        _file(data / "models" / "clip-vit-b-32.onnx", OLD),
        _file(data / "models" / "retired" / "clip-vit-b-32.onnx", OLD),
        _file(data / "cache" / "cuda-jit" / "index", OLD),
        _file(data / "cache" / "taste_thumbs" / "x.jpg", OLD),
        _file(data / "something-else" / "x", OLD),
        _file(data / "text_profiles.json", OLD),
        _file(data.parent / "movies" / "Heat (1995)" / "poster.jpg", OLD),
    ]

    report = await _run(sessions)

    assert report.items == []
    assert all(p.exists() for p in never)


async def test_the_taste_maps_and_the_numba_cache_are_never_listed(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    kept = [
        _file(data / "cache" / "taste-map" / f"{SHA}.npz", OLD),
        _file(data / "cache" / "taste-map" / f"{'b' * 64}.npz", OLD),
        _file(data / "cache" / "taste-map" / f"{SHA}.npz.tmp.npz", OLD),
        _file(data / "cache" / "numba" / "umap_layouts" / "x.nbi", OLD),
        _file(data / "cache" / "numba" / "pynndescent" / "y.nbc", OLD),
    ]

    async with sessions() as session:
        planned = await retention.plan(session, now=NOW)
    report = await _run(sessions)

    for listed in (planned.items, report.items):
        assert not [i for i in listed if "taste-map" in i.name or "numba" in i.name]
    assert report.items == []
    assert all(p.exists() for p in kept)


async def test_the_connection_key_is_never_listed(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    """The key that decrypts the stored connection secrets: losing it means retyping every
    key, so no rule names its folder, however old the files in it."""
    kept = [
        _file(data / "secrets" / "connections.key", OLD),
        _file(data / "secrets" / ".connections.key.0123456789abcdef", OLD),
    ]

    async with sessions() as session:
        planned = await retention.plan(session, now=NOW)
    report = await _run(sessions)

    for listed in (planned.items, report.items):
        assert not [i for i in listed if "secrets" in i.name or "connections" in i.name]
    assert report.items == []
    assert all(p.exists() for p in kept)


async def test_a_dry_run_deletes_nothing_and_lists_exactly_what_then_goes(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        movie = await _movie(session, 1)
        await _run_row(session, movie)
        answered, _ = await _run_row(session, movie)
        await _answer(session, movie, answered, RECENT, "answer-1")
        await _job(session)
        await session.commit()
    _folder(settings.runs_dir / "20261101T000000Z-heat", OLD)
    _file(data / "cache" / "thumbs" / "x-320.jpg", OLD)
    before = sorted(p.relative_to(data).as_posix() for p in data.rglob("*"))

    dry = await _run(sessions, dry_run=True)
    after_dry = sorted(p.relative_to(data).as_posix() for p in data.rglob("*"))
    async with sessions() as session:
        jobs_after_dry = await session.scalar(select(func.count()).select_from(Job))
    real = await _run(sessions)

    assert dry.dry_run and not real.dry_run
    assert after_dry == before and jobs_after_dry == 1
    assert [(i.rule, i.name) for i in dry.items] == [(i.rule, i.name) for i in real.items]
    assert {i.rule for i in real.items} == {"jobs", "runs", "run_folders", "thumbnails"}
    assert real.to_result()["count"] == 4
    assert "items" not in real.to_result()
    assert all("/" not in str(v) for v in real.to_result()["rules"].values())
    # Nothing is left to delete.
    assert (await _run(sessions)).items == []


async def test_the_retention_schedule_is_not_due_when_first_seen(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    from marquee.jobs import schedules
    from marquee.jobs.registry import default_registry

    schedule = next(s for s in schedules.SCHEDULES if s.name == "retention")
    assert schedule.first_due == "after_one_interval"
    async with sessions() as session:
        queued = await schedules.run_due(session, [schedule], default_registry())
        row = await session.scalar(select(JobSchedule).where(JobSchedule.name == "retention"))
        now = await session.scalar(select(func.now()))
        jobs = await session.scalar(select(func.count()).select_from(Job))
        await session.execute(text("select 1"))
    assert queued == [] and jobs == 0
    assert row is not None and row.last_job_id is None
    assert row.next_due_at - now >= timedelta(hours=settings.RETENTION_INTERVAL_HOURS) - timedelta(
        seconds=5
    )


# ── Inside run folders: run_copies and run_slim ───────────────────────────

STAGES = runs.STAGE_FOLDERS


def _inside(folder: str, when: datetime, *, large_copy: bool = True) -> Path:
    """Fill a run's folder the way a run leaves it: downloads, archive, log, a folder no rule
    names, the engine's stage folders (one copy each), and ``large/``."""
    path = settings.runs_dir / folder
    _file(path / runs.RUN_ARCHIVE, when, b"{}")
    _file(path / "pipeline.log", when, b"log")
    _file(path / "notes" / "keep.txt", when, b"keep")
    for stage in STAGES:
        _file(path / stage / "a.jpg", when, b"copy")
    if large_copy:
        _file(path / "large" / "a.jpg", when, b"large copy")
    return path


def _left(folder: str) -> list[str]:
    return sorted(p.name for p in (settings.runs_dir / folder).iterdir())


def _stage_names(folder: str) -> list[str]:
    return [f"runs/{folder}/{stage}" for stage in STAGES]


async def test_run_copies_sweep_stage_folders_of_every_run_that_is_not_running(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        movie = await _movie(session, 1)
        _, failed_folder = await _run_row(session, movie, when=RECENT, state="failed")
        _, masked_folder = await _run_row(session, movie, when=RECENT, masked=True)
        _, done_folder = await _run_row(session, movie, when=NOW)
        _, running_folder = await _run_row(session, movie, when=NOW, state="running")
        await session.commit()
    for folder in (failed_folder, masked_folder, done_folder, running_folder):
        _inside(folder, RECENT)

    dry = await _run(sessions, dry_run=True)
    real = await _run(sessions)

    expected = [
        *_stage_names(failed_folder),
        *_stage_names(masked_folder),
        *_stage_names(done_folder),
    ]
    assert _names(dry, "run_copies") == expected
    assert [(i.rule, i.name, i.size_bytes) for i in dry.items] == [
        (i.rule, i.name, i.size_bytes) for i in real.items
    ]
    assert all(i.size_bytes == 4 and i.rows == 0 for i in real.items)
    assert real.totals()["run_copies"] == {
        "count": 3 * len(STAGES),
        "bytes": 12 * len(STAGES),
        "rows": 0,
    }
    assert _names(real, "run_slim") == []
    kept = sorted(["a.jpg", runs.RUN_ARCHIVE, "pipeline.log", "notes", "large"])
    for folder in (failed_folder, masked_folder, done_folder):
        assert _left(folder) == kept
        assert (settings.runs_dir / folder / "large" / "a.jpg").read_bytes() == b"large copy"
    assert set(STAGES) <= set(_left(running_folder))
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(PosterRun)) == 4
        assert await session.scalar(select(func.count()).select_from(RunCandidate)) == 8
    assert (await _run(sessions)).items == []


async def test_run_copies_leave_a_link_and_say_so(
    data: Path, sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    _file(outside / "keep.jpg", OLD, b"not the run's")
    async with sessions() as session:
        movie = await _movie(session, 1)
        _, linked_stage = await _run_row(session, movie, when=RECENT)
        _, linked_run = await _run_row(session, movie, when=NOW)
        await session.commit()
    _inside(linked_stage, RECENT)
    gated = settings.runs_dir / linked_stage / "gated"
    (gated / "a.jpg").unlink()
    gated.rmdir()
    gated.symlink_to(outside)
    real_folder = _inside("elsewhere-run", RECENT)
    real_target = tmp_path / "linked-run"
    real_folder.rename(real_target)
    (settings.runs_dir / linked_run).rename(tmp_path / "unused")
    (settings.runs_dir / linked_run).symlink_to(real_target)

    report = await _run(sessions)

    assert f"runs/{linked_stage}/gated" not in _names(report, "run_copies")
    assert len(_names(report, "run_copies")) == len(STAGES) - 1
    assert any(f"runs/{linked_stage}/gated is a link" in note for note in report.kept)
    assert any(f"runs/{linked_run} is a link" in note for note in report.kept)
    assert gated.is_symlink() and (outside / "keep.jpg").read_bytes() == b"not the run's"
    assert all((real_target / stage).is_dir() for stage in STAGES)


async def test_run_slim_drops_large_copies_30_days_after_the_newest_answer(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    day31 = NOW - timedelta(days=31)
    day29 = NOW - timedelta(days=29)
    async with sessions() as session:
        movies = [await _movie(session, n) for n in range(1, 6)]
        slim, slim_folder = await _run_row(session, movies[0], when=OLD)
        await _answer(session, movies[0], slim, day31, "a-31")
        young, young_folder = await _run_row(session, movies[1], when=OLD)
        await _answer(session, movies[1], young, day29, "a-29")
        _, unanswered_folder = await _run_row(session, movies[2], when=OLD - timedelta(days=300))
        again, again_folder = await _run_row(session, movies[3], when=OLD)
        await _answer(session, movies[3], again, day31, "a-again-1")
        await _answer(session, movies[3], again, RECENT, "a-again-2", action="rank")
        revoked, revoked_folder = await _run_row(session, movies[4], when=OLD)
        revoked_answer = await _answer(session, movies[4], revoked, day31, "a-rev")
        await _answer(session, movies[4], revoked, RECENT, "a-rev-r", revokes=revoked_answer)
        _, masked_folder = await _run_row(session, movies[0], when=day31, masked=True)
        await session.commit()
    folders = (
        slim_folder,
        young_folder,
        unanswered_folder,
        again_folder,
        revoked_folder,
        masked_folder,
    )
    for folder in folders:
        _inside(folder, OLD)

    dry = await _run(sessions, dry_run=True)
    real = await _run(sessions)

    expected = [f"runs/{slim_folder}/large", f"runs/{revoked_folder}/large"]
    assert _names(dry, "run_slim") == _names(real, "run_slim") == expected
    assert all(i.size_bytes == 10 for i in real.items if i.rule == "run_slim")
    assert _names(real, "runs") == []
    assert "large" not in _left(slim_folder)
    assert {"a.jpg", runs.RUN_ARCHIVE, "pipeline.log", "notes"} <= set(_left(slim_folder))
    # A revoke is no answer: it does not restart the 30 days.
    assert "large" not in _left(revoked_folder)
    # 29 days after its answer, no answer at any age, a second answer 10 days ago, and a
    # masked run: each keeps its large copies.
    for folder in (young_folder, unanswered_folder, again_folder, masked_folder):
        assert (settings.runs_dir / folder / "large" / "a.jpg").is_file()
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(PosterRun)) == 6
        assert await session.scalar(select(func.count()).select_from(RunCandidate)) == 12
        assert await session.scalar(select(func.count()).select_from(PreferenceEvent)) == 6
    assert (await _run(sessions)).items == []


async def test_a_run_the_runs_rule_deletes_is_listed_once_under_runs(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        movie = await _movie(session, 1)
        stale, stale_folder = await _run_row(session, movie, when=NOW - timedelta(days=60))
        newest, newest_folder = await _run_row(session, movie, when=RECENT)
        await _answer(session, movie, stale, NOW - timedelta(days=50), "answer-old")
        await _answer(session, movie, newest, RECENT, "answer-new")
        await session.commit()
    _inside(stale_folder, OLD)
    _inside(newest_folder, RECENT)

    dry = await _run(sessions, dry_run=True)
    real = await _run(sessions)

    for report in (dry, real):
        assert _names(report, "runs") == [f"run {stale} ({stale_folder})"]
        assert not [name for name in _names(report, "run_copies") if stale_folder in name]
        assert not [name for name in _names(report, "run_slim") if stale_folder in name]
        assert _names(report, "run_copies") == _stage_names(newest_folder)
        assert _names(report, "run_slim") == []
    assert not (settings.runs_dir / stale_folder).exists()
    assert (await _run(sessions)).items == []


async def test_an_item_whose_run_no_longer_meets_the_rule_stays(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        movie = await _movie(session, 1)
        run_id, folder = await _run_row(session, movie, when=OLD)
        await _answer(session, movie, run_id, NOW - timedelta(days=31), "answer-1")
        other = await _movie(session, 2)
        _, running_folder = await _run_row(session, other, when=RECENT)
        await session.commit()
    _inside(folder, RECENT)
    _inside(running_folder, RECENT)
    async with sessions() as session:
        planned = await retention.plan(session, now=NOW)
    assert f"runs/{folder}/large" in _names(planned, "run_slim")
    assert _stage_names(running_folder)[0] in _names(planned, "run_copies")
    # A second answer restarts the 30 days, and the other run is running again: neither
    # item meets its rule any more when it would go.
    async with sessions() as session:
        await _answer(session, movie, run_id, RECENT, "answer-2", action="rank")
        await session.execute(
            text("update poster_runs set state = 'running' where run_folder = :f"),
            {"f": running_folder},
        )
        await session.commit()
        gone = await retention._delete_inside_runs(
            session, NOW, data, [i for i in planned.items if i.rule in ("run_copies", "run_slim")]
        )

    assert f"runs/{folder}/large" not in [i.name for i in gone]
    assert (settings.runs_dir / folder / "large" / "a.jpg").is_file()
    assert (settings.runs_dir / running_folder / "gated").is_dir()
    # The answered run still meets run_copies, so its stage folders went.
    assert not (settings.runs_dir / folder / "gated").exists()


async def test_a_saved_retention_days_value_is_followed(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    from marquee.library import app_settings

    async with sessions() as session:
        ten_days = await _job(session, finished=RECENT)
        await session.commit()
    assert _names(await _plan(sessions), "jobs") == []

    async with sessions() as session:
        await app_settings.save(session, {"retention_days": 7})
    report = await _plan(sessions)
    assert _names(report, "jobs") == [f"job {ten_days}"]
    assert report.days == 7


async def test_deployed_backups_of_movies_retired_over_thirty_days_go_while_rollback_backups_stay(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        present = await _movie(session, 1)
        grace = await _movie(session, 2)
        expired = await _movie(session, 3)
        await session.execute(
            Movie.__table__.update()
            .where(Movie.id == grace)
            .values(is_present=False, retired_at=NOW - timedelta(days=20))
        )
        await session.execute(
            Movie.__table__.update()
            .where(Movie.id == expired)
            .values(is_present=False, retired_at=NOW - timedelta(days=31))
        )
        await session.commit()

    present_dir = _folder(
        data / "backups" / "deployed" / str(present), OLD, {f"{SHA}.jpg": b"keep1"}
    )
    grace_dir = _folder(data / "backups" / "deployed" / str(grace), OLD, {f"{SHA}.jpg": b"keep2"})
    expired_dir = _folder(
        data / "backups" / "deployed" / str(expired), RECENT, {f"{SHA}.jpg": b"gone1"}
    )
    orphan_old = _folder(
        data / "backups" / "deployed" / "999", NOW - timedelta(days=31), {f"{SHA}.jpg": b"gone2"}
    )
    orphan_fresh = _folder(
        data / "backups" / "deployed" / "998", NOW - timedelta(days=5), {f"{SHA}.jpg": b"keep3"}
    )
    rollback = _file(data / "backups" / "posters" / str(expired) / f"{SHA}.jpg", OLD, b"rollback")
    (data / "backups" / "deployed" / "a-link").symlink_to(data.parent)

    planned = await _plan(sessions)
    report = await _run(sessions)

    expected = sorted([f"backups/deployed/{expired}", "backups/deployed/999"])
    assert _names(planned, "deployed_backups") == expected
    assert _names(report, "deployed_backups") == expected
    assert not expired_dir.exists() and not orphan_old.exists()
    assert present_dir.exists() and grace_dir.exists() and orphan_fresh.exists()
    # Rollback backups in backups/posters/ are never deleted, even for retired movies.
    assert rollback.exists()
    assert any("backups/deployed/a-link is a link" in note for note in report.kept)


async def test_unretiring_a_movie_before_retention_deletes_saves_its_deployed_backup(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        returned = await _movie(session, 1)
        await session.execute(
            Movie.__table__.update()
            .where(Movie.id == returned)
            .values(is_present=False, retired_at=NOW - timedelta(days=40))
        )
        await session.commit()
    folder = _folder(data / "backups" / "deployed" / str(returned), OLD, {f"{SHA}.jpg": b"saved"})

    planned = await _plan(sessions)
    assert _names(planned, "deployed_backups") == [f"backups/deployed/{returned}"]

    # A library sync brings the movie back in Radarr: run() re-checks and keeps it.
    async with sessions() as session:
        await session.execute(
            Movie.__table__.update()
            .where(Movie.id == returned)
            .values(is_present=True, retired_at=None)
        )
        await session.commit()
        boundary = retention.boundary_for_roots(
            {"data": data}, access="read_write", purpose="retention"
        )
        kept_movies, expired_movies = await retention._deployed_backup_movies(
            session, NOW - timedelta(days=retention.DEPLOYED_BACKUP_DAYS)
        )
    assert returned in kept_movies and returned not in expired_movies
    assert folder.exists() and boundary is not None


async def test_a_run_s_source_cache_stays_while_a_run_is_active(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        await _job(session, kind="poster_run", job_class="gpu", state="running")
        await session.commit()
    kept = _folder(
        data / "cache" / "sources" / "00000043", NOW - timedelta(hours=25), {"a.jpg": b"x"}
    )
    report = await _run(sessions)
    assert kept.exists()
    assert any("sources/00000043 is kept: a queued or running job" in n for n in report.kept)


async def test_an_unranked_runs_answers_count_for_both_run_rules(
    data: Path, sessions: async_sessionmaker[AsyncSession]
) -> None:
    """Dismissed or used, an unranked run is an answered run: the movie's older runs go at
    once, and its own large copies 30 days after the answer. An undone answer counts too, as
    it does on a ranked run (``answered`` in artwork/runs.py)."""
    day31 = NOW - timedelta(days=31)
    async with sessions() as session:
        movies = [await _movie(session, n) for n in range(1, 4)]
        older = [(await _run_row(session, movie, when=OLD))[1] for movie in movies]
        newest = []
        for n, (movie, action) in enumerate(
            zip(movies, ("select", "dismiss", "dismiss"), strict=True)
        ):
            run_id, folder = await _run_row(session, movie, when=OLD)
            run = await session.get(PosterRun, run_id)
            assert run is not None
            run.run_type = "unranked"
            newest.append(folder)
            answer = await _answer(session, movie, run_id, day31, f"a-{n}", action=action)
            if n == 2:
                await _answer(session, movie, run_id, day31, "undo", revokes=answer)
        await session.commit()
    for folder in newest:
        _inside(folder, OLD)

    report = await _run(sessions)

    assert _names(report, "run_slim") == [f"runs/{folder}/large" for folder in newest]
    assert [(data / "runs" / folder).exists() for folder in older] == [False, False, False]
    assert all((data / "runs" / folder).exists() for folder in newest)
