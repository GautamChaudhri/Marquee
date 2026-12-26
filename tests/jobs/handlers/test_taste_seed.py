"""The taste_seed handler against a real PostgreSQL server, a scratch library, and a fake
GPU child that stands in for the trainer."""

from __future__ import annotations

import hashlib
import threading
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import cv2
import numpy as np
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee.cancellation import JobCancelledError
from marquee.config import pipeline_settings, settings
from marquee.db import engine as db_engine_module
from marquee.db.engine import create_session_factory
from marquee.db.models import (
    Artwork,
    Deployment,
    Exemplar,
    Job,
    Movie,
    PreferenceEvent,
    TasteProfile,
)
from marquee.fs.paths import FoldersNotSetError, PathMapper, RootMapping
from marquee.jobs.handlers import gpu as gpu_module
from marquee.jobs.handlers import taste_seed as handler
from marquee.jobs.registry import JobContext, PermanentJobError
from marquee.ml.artifact_codec import unicode_array
from marquee.taste import exemplars, jump_start, rebuild, seed, trainer

pytestmark = pytest.mark.db
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
RADARR = "/radarr/movies"


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
def library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, database_url: str) -> Path:
    real = db_engine_module.create_engine
    monkeypatch.setattr(handler, "create_engine", lambda url=None: real(database_url))
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_DIR", tmp_path / "data" / "ml" / "seed")
    monkeypatch.setattr(
        pipeline_settings, "TASTE_PROFILE_PATH", tmp_path / "data" / "ml" / "profile.npz"
    )
    monkeypatch.setattr(seed, "missing_models", lambda models=None: [])
    root = tmp_path / "Movies"
    root.mkdir()

    async def mapper(_session: AsyncSession) -> PathMapper:
        return PathMapper([RootMapping(PurePosixPath(RADARR), root)])

    monkeypatch.setattr(handler.library_folders, "mapper", mapper)
    return root


def _image(n: int) -> np.ndarray:
    return np.random.default_rng(n).integers(0, 255, (750, 500, 3), dtype=np.uint8)


async def _movie(
    sessions: async_sessionmaker[AsyncSession],
    root: Path,
    radarr_id: int,
    name: str,
    *,
    origin: str | None = "library",
    poster: bool = True,
) -> int:
    folder = root / name
    folder.mkdir()
    (folder / f"{name} - [Bluray-1080p].mkv").write_bytes(b"")
    if poster:
        assert cv2.imwrite(str(folder / "poster.jpg"), _image(radarr_id))
    async with sessions() as session:
        movie = Movie(
            radarr_id=radarr_id,
            title=name,
            sort_title=name.lower(),
            radarr_path=f"{RADARR}/{name}",
            has_file=True,
            last_seen_at=NOW,
        )
        session.add(movie)
        await session.flush()
        if origin is not None:
            session.add(
                Artwork(
                    movie_id=movie.id,
                    artwork_kind="poster",
                    file_name="poster.jpg",
                    sha256="0" * 64,
                    size_bytes=1,
                    file_modified_at=NOW,
                    origin=origin,
                    first_seen_at=NOW,
                    last_seen_at=NOW,
                )
            )
        await session.commit()
        return movie.id


async def _library(sessions: async_sessionmaker[AsyncSession], root: Path) -> dict[str, int]:
    """Two hand picks, one poster Marquee wrote, one folder with no poster."""
    return {
        "heat": await _movie(sessions, root, 1, "Heat (1995)"),
        "alien": await _movie(sessions, root, 2, "Alien (1979)"),
        "dunkirk": await _movie(sessions, root, 3, "Dunkirk (2017)", origin="marquee"),
        "empty": await _movie(sessions, root, 4, "Empty (2001)", origin=None, poster=False),
    }


_next_job = iter(range(500, 1000))


async def _job(sessions: async_sessionmaker[AsyncSession]) -> int:
    job_id = next(_next_job)
    async with sessions() as session:
        session.add(Job(id=job_id, kind="taste_seed", job_class="gpu", state="running"))
        await session.commit()
    return job_id


def _context(job_id: int, gpu: Any, payload: dict[str, Any] | None = None) -> JobContext:
    return JobContext(job_id, payload or {}, threading.Event(), lambda *_: None, gpu_runner=gpu)


def _child(
    progress: list[tuple] | None = None,
    cancel: threading.Event | None = None,
    calls: list[dict] | None = None,
) -> Any:
    """Runs the real child function in this process, with this job's progress and cancel."""

    async def gpu(function: str, payload: dict) -> dict:
        assert function == handler.CHILD_FUNCTION
        if calls is not None:
            calls.append(payload)

        def record(*value: Any) -> None:
            if progress is not None:
                progress.append(value)

        return gpu_module.taste_seed(payload, cancel or threading.Event(), record)

    return gpu


@pytest.fixture(autouse=True)
def trainer_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Stands in for the trainer: a profile of the staged files, where the command writes it."""
    calls: list[dict] = []

    def rebuild_profile(**kwargs: Any) -> Path:
        calls.append(kwargs)
        staged = kwargs["training_dir"]
        names = sorted(p.name for p in staged.iterdir())
        hashes = [hashlib.sha256((staged / name).read_bytes()).hexdigest() for name in names]
        profile = Path(pipeline_settings.TASTE_PROFILE_PATH)
        np.savez(
            profile,
            embeddings=np.ones((len(names), 512), dtype=np.float32),
            poster_names=unicode_array(names),
            poster_sha256s=unicode_array(hashes),
        )
        return profile

    monkeypatch.setattr(trainer, "rebuild_profile", rebuild_profile)
    monkeypatch.setattr(gpu_module, "apply_engine", lambda payload: None)
    return calls


async def test_a_seed_reads_the_library_stages_builds_and_imports(
    sessions: async_sessionmaker[AsyncSession], library: Path, trainer_calls: list[dict]
) -> None:
    ids = await _library(sessions, library)
    calls: list[dict] = []
    progress: list[tuple] = []

    result = await handler.taste_seed(_context(await _job(sessions), _child(progress, calls=calls)))

    (call,) = calls
    assert [m.radarr_id for m in call["movies"]] == [2, 3, 4, 1]  # by Radarr's path
    assert set(call["engine"]) >= {"fields", "text"}
    (trained,) = trainer_calls
    staged = seed.SeedPaths.from_settings().staged_dir
    assert trained["training_dir"] == staged
    assert trained["positive_weights"] == {"Alien (1979).png": 1.0, "Heat (1995).png": 1.0}
    assert sorted(p.name for p in staged.iterdir()) == ["Alien (1979).png", "Heat (1995).png"]
    # Each recorded library poster, in the order the preview lists them.
    assert progress == [
        (0, 2, seed.PROGRESS_READING),
        (1, 2, seed.PROGRESS_READING),
        (2, 2, seed.PROGRESS_READING),
    ]
    assert result["skipped"] is None and result["reused"] is False
    assert result["exemplars"] == 2
    assert result["library"] == {"read": 4, "skipped": 2, "duplicates": 0, "same_name": 0}
    async with sessions() as session:
        rows = (await session.scalars(select(Exemplar).order_by(Exemplar.movie_id))).all()
        profile = await session.scalar(select(TasteProfile))
        listed = await seed.recorded_posters(session)
    assert [(r.movie_id, r.source, r.state, r.polarity) for r in rows] == [
        (ids["heat"], "seed", "active", "positive"),
        (ids["alien"], "seed", "active", "positive"),
    ]
    assert listed == [ids["alien"], ids["heat"]]
    assert profile is not None and profile.source == "seed" and profile.is_active
    assert result["profile_id"] == profile.id and result["sha256"] == profile.sha256
    assert (settings.exemplars_dir / rows[0].file_name).is_file()

    # Run again: the records are its own import, so there is nothing left to do.
    again = await handler.taste_seed(_context(await _job(sessions), None))
    assert again["skipped"] == "Taste profile already built"
    assert (again["exemplars"], again["profile_id"]) == (2, profile.id)
    assert len(trainer_calls) == 1


async def test_a_second_attempt_builds_from_the_set_the_first_staged(
    sessions: async_sessionmaker[AsyncSession],
    library: Path,
    monkeypatch: pytest.MonkeyPatch,
    trainer_calls: list[dict],
) -> None:
    await _library(sessions, library)
    working = trainer.rebuild_profile

    def failing(**kwargs: Any) -> Path:
        raise RuntimeError("the GPU process died")

    monkeypatch.setattr(trainer, "rebuild_profile", failing)
    with pytest.raises(RuntimeError, match="died"):
        await handler.taste_seed(_context(await _job(sessions), _child()))
    paths = seed.SeedPaths.from_settings()
    assert paths.staged_set_exists()
    monkeypatch.setattr(trainer, "rebuild_profile", working)

    async def no_library(_session: AsyncSession) -> PathMapper:
        raise AssertionError("a staged set is built from as it is; the library is not read")

    monkeypatch.setattr(handler.library_folders, "mapper", no_library)
    calls: list[dict] = []
    progress: list[tuple] = []
    result = await handler.taste_seed(_context(await _job(sessions), _child(progress, calls=calls)))

    assert calls[0]["movies"] is None
    assert result["reused"] is True and result["library"] is None
    assert trainer_calls[-1]["positive_weights"] == {
        "Alien (1979).png": 1.0,
        "Heat (1995).png": 1.0,
    }
    assert progress == []
    async with sessions() as session:
        assert len((await session.scalars(select(Exemplar))).all()) == 2


async def test_the_seed_refuses_as_the_command_does(
    sessions: async_sessionmaker[AsyncSession], library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await _library(sessions, library)

    # Marquee has written to the library: no scan.
    async with sessions() as session:
        session.add(
            Deployment(
                movie_id=ids["dunkirk"],
                artwork_kind="poster",
                action="deploy",
                initiated_by="owner",
                file_name="poster.jpg",
                new_sha256="a" * 64,
                new_size_bytes=1,
            )
        )
        await session.commit()
    with pytest.raises(
        PermanentJobError,
        match="^Marquee has deployed 1 posters, so the library no longer holds only your own$",
    ):
        await handler.taste_seed(_context(await _job(sessions), None))
    async with sessions() as session:
        for row in (await session.scalars(select(Deployment))).all():
            await session.delete(row)
        await session.commit()

    # Missing model files.
    monkeypatch.setattr(seed, "missing_models", lambda models=None: ["CLIP", "DINOv2"])
    with pytest.raises(
        PermanentJobError,
        match="^Model files missing: CLIP, DINOv2. Restart the Marquee container.$",
    ):
        await handler.taste_seed(_context(await _job(sessions), None))
    monkeypatch.setattr(seed, "missing_models", lambda models=None: [])

    # No folders set.
    async def not_set(_session: AsyncSession) -> PathMapper:
        raise FoldersNotSetError()

    monkeypatch.setattr(handler.library_folders, "mapper", not_set)
    with pytest.raises(PermanentJobError):
        await handler.taste_seed(_context(await _job(sessions), None))
    assert not seed.SeedPaths.from_settings().staged_set_exists()

    # Exemplar records from feedback: the profile is built from them, once there is one.
    async with sessions() as session:
        data = b"a poster from feedback"
        session.add(
            Exemplar(
                movie_id=ids["heat"],
                polarity="positive",
                weight=1.0,
                source="seed",
                state="active",
                sha256=exemplars.sha256_of(data),
                file_name=exemplars.keep(data, ".png"),
                staged_name="Heat (1995).png",
                created_at=NOW,
            )
        )
        await session.commit()
    with pytest.raises(PermanentJobError, match="^Training posters: 1 · Taste profile: Not built$"):
        await handler.taste_seed(_context(await _job(sessions), None))
    path = Path(pipeline_settings.TASTE_PROFILE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"a profile")
    with pytest.raises(
        PermanentJobError,
        match="^The taste profile is already built from 1 training posters. Rebuild it instead.$",
    ):
        await handler.taste_seed(_context(await _job(sessions), None))


async def test_a_library_with_no_poster_that_decodes_seeds_nothing(
    sessions: async_sessionmaker[AsyncSession], library: Path
) -> None:
    await _movie(sessions, library, 1, "Heat (1995)", poster=False)
    with pytest.raises(PermanentJobError, match="^No library poster could be read$"):
        await handler.taste_seed(_context(await _job(sessions), _child()))
    assert not seed.SeedPaths.from_settings().staged_set_exists()


async def test_a_cancel_while_reading_stages_nothing(
    sessions: async_sessionmaker[AsyncSession], library: Path
) -> None:
    await _library(sessions, library)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(JobCancelledError):
        await handler.taste_seed(_context(await _job(sessions), _child(cancel=cancel)))
    assert not seed.SeedPaths.from_settings().staged_set_exists()


async def test_the_preview_says_what_a_seed_would_read_and_why_it_cannot(
    sessions: async_sessionmaker[AsyncSession], library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with sessions() as session:
        found = await handler.preview(session)
    assert (found.movie_ids, found.refusal) == (
        [],
        "Library not synced yet",
    )

    ids = await _library(sessions, library)
    async with sessions() as session:
        found = await handler.preview(session)
    assert found.movie_ids == [ids["alien"], ids["heat"]]
    assert (found.staged, found.exemplars, found.refusal, found.job) == (None, 0, None, None)

    monkeypatch.setattr(seed, "missing_models", lambda models=None: ["CLIP"])
    async with sessions() as session:
        assert (await handler.preview(session)).refusal == (
            "Model files missing: CLIP. Restart the Marquee container."
        )
    monkeypatch.setattr(seed, "missing_models", lambda models=None: [])

    # Movies, and no poster under the name in use: the reason says where to set the name.
    async with sessions() as session:
        await session.execute(update(Artwork).values(origin="marquee"))
        found = await handler.preview(session)
        await session.rollback()
    assert found.refusal is not None
    assert found.refusal == (
        "No posters named poster found in the movie folders. Set the poster file name in "
        "Settings, Automation, then sync the library."
    )

    await handler.taste_seed(_context(await _job(sessions), _child()))
    async with sessions() as session:
        found = await handler.preview(session)
    assert found.exemplars == 2 and found.staged is None
    assert found.refusal is not None and "already built from 2 training posters" in found.refusal
    assert found.job is not None and found.job.kind == "taste_seed"


# ── The read of the library that builds no profile ────────────────────────


def _reader(progress: list[tuple] | None = None) -> Any:
    """Runs the real child function of the read in this process."""

    async def gpu(function: str, payload: dict) -> dict:
        assert function == handler.READ_FUNCTION
        return gpu_module.library_read(
            payload,
            threading.Event(),
            lambda *value: progress.append(value) if progress is not None else None,
        )

    return gpu


async def _hand_picked(
    sessions: async_sessionmaker[AsyncSession], answer: bool | None = True
) -> None:
    async with sessions() as session:
        await jump_start.write(session, jump_start.State(state="active", hand_picked=answer))
        await session.commit()


async def _read(sessions: async_sessionmaker[AsyncSession], gpu: Any) -> dict[str, Any]:
    return await handler.taste_seed(_context(await _job(sessions), gpu, handler.READ_ONLY))


async def _exemplars(sessions: async_sessionmaker[AsyncSession]) -> list[tuple]:
    """Every exemplar, without what only says when or in which order it was made."""
    async with sessions() as session:
        rows = await session.scalars(select(Exemplar).order_by(Exemplar.movie_id))
        return [
            tuple(
                getattr(row, column.key)
                for column in Exemplar.__table__.columns
                if column.key not in ("id", "created_at", "updated_at")
            )
            for row in rows
        ]


async def test_a_read_makes_the_seeds_own_training_posters_and_no_profile(
    sessions: async_sessionmaker[AsyncSession], library: Path, trainer_calls: list[dict]
) -> None:
    ids = await _library(sessions, library)
    await _hand_picked(sessions)
    progress: list[tuple] = []

    result = await _read(sessions, _reader(progress))

    assert result["skipped"] is None and result["reused"] is False
    assert result["message"] == "Library posters read: 2"
    assert (result["exemplars"], result["rebuild_job_id"]) == (2, None)
    assert result["library"] == {"read": 4, "skipped": 2, "duplicates": 0, "same_name": 0}
    assert progress == [(n, 2, seed.PROGRESS_READING) for n in range(3)]
    read = await _exemplars(sessions)
    async with sessions() as session:
        rows = (await session.scalars(select(Exemplar))).all()
        assert await session.scalar(select(TasteProfile)) is None
        assert await rebuild.is_first(session)
    assert {row.movie_id for row in rows} == {ids["heat"], ids["alien"]}
    assert all((settings.exemplars_dir / row.file_name).is_file() for row in rows)
    assert trainer_calls == [] and not Path(pipeline_settings.TASTE_PROFILE_PATH).exists()

    # Again: the staged set is used as it is, and nothing is added.
    again = await _read(sessions, None)
    assert (again["exemplars"], again["reused"], again["library"]) == (0, True, None)
    assert again["message"] == "Library posters read: 2"
    assert await _exemplars(sessions) == read

    # The full seed of the same library makes the same rows.
    async with sessions() as session:
        await session.execute(delete(Exemplar))
        await session.commit()
    await handler.taste_seed(_context(await _job(sessions), _child()))
    assert await _exemplars(sessions) == read


async def test_a_read_leaves_the_owners_own_choices_alone(
    sessions: async_sessionmaker[AsyncSession], library: Path
) -> None:
    """A movie the owner already chose a poster for keeps that one, and a library poster taken
    back does not return."""
    ids = await _library(sessions, library)
    await _hand_picked(sessions)
    async with sessions() as session:
        for movie, source, state in (
            ("heat", "feedback", "active"),
            ("alien", "seed", "removed"),
        ):
            data = movie.encode()
            event = PreferenceEvent(
                movie_id=ids[movie],
                action="select" if source == "feedback" else "remove",
                exposed=[],
                context={},
                idempotency_key=movie,
                created_at=NOW,
            )
            session.add(event)
            await session.flush()
            session.add(
                Exemplar(
                    movie_id=ids[movie],
                    polarity="positive",
                    weight=1.0,
                    source=source,
                    state=state,
                    sha256=exemplars.sha256_of(data),
                    file_name=exemplars.keep(data, ".jpg"),
                    staged_name=f"{movie}.png",
                    source_file=f"{movie}.jpg" if source == "feedback" else None,
                    ended_at=NOW if state == "removed" else None,
                    event_id=event.id if source == "feedback" else None,
                    ended_by_event_id=event.id if state == "removed" else None,
                    created_at=NOW,
                )
            )
        await session.commit()
    before = await _exemplars(sessions)

    result = await _read(sessions, _reader())

    assert (result["exemplars"], result["message"]) == (0, "Library posters read: 2")
    assert await _exemplars(sessions) == before


async def test_a_read_that_reaches_the_minimum_queues_the_first_build(
    sessions: async_sessionmaker[AsyncSession], library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _library(sessions, library)
    await _hand_picked(sessions)
    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", 2)

    result = await _read(sessions, _reader())

    async with sessions() as session:
        job = await session.scalar(select(Job).where(Job.kind == "taste_rebuild"))
        assert job is not None and result["rebuild_job_id"] == job.id
        assert job.payload["revision"] == await exemplars.revision(session)


async def test_a_read_refuses_what_it_cannot_do(
    sessions: async_sessionmaker[AsyncSession], library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _hand_picked(sessions)
    with pytest.raises(PermanentJobError, match="^Library not synced yet$"):
        await _read(sessions, None)
    await _library(sessions, library)

    # No model is needed to read, so none is asked for.
    monkeypatch.setattr(seed, "missing_models", lambda models=None: ["CLIP"])
    async with sessions() as session:
        assert (await handler.read_preview(session)).refusal is None

    async def not_set(_session: AsyncSession) -> PathMapper:
        raise FoldersNotSetError()

    with monkeypatch.context() as patch:
        patch.setattr(handler.library_folders, "mapper", not_set)
        with pytest.raises(PermanentJobError, match="Library folders"):
            await _read(sessions, None)

    path = Path(pipeline_settings.TASTE_PROFILE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"a profile")
    with pytest.raises(PermanentJobError, match="^A taste profile exists$"):
        await _read(sessions, None)
    assert await _exemplars(sessions) == []


async def _deployed(
    sessions: async_sessionmaker[AsyncSession], movie_id: int, origin: str = "marquee"
) -> None:
    """Marquee wrote this movie's poster."""
    async with sessions() as session:
        session.add(
            Deployment(
                movie_id=movie_id,
                artwork_kind="poster",
                action="deploy",
                initiated_by="owner",
                file_name="poster.jpg",
                new_sha256="a" * 64,
                new_size_bytes=1,
            )
        )
        await session.execute(
            update(Artwork).where(Artwork.movie_id == movie_id).values(origin=origin)
        )
        await session.commit()


async def test_a_read_goes_on_after_a_choice_deployed_and_never_takes_marquees_poster(
    sessions: async_sessionmaker[AsyncSession], library: Path
) -> None:
    """The full seed is refused then. The read is not: Heat's poster is Marquee's now, and is
    not the owner's; Alien's is still the library's own."""
    ids = await _library(sessions, library)
    await _hand_picked(sessions)
    await _deployed(sessions, ids["heat"])
    with pytest.raises(PermanentJobError, match="^Marquee has deployed 1 posters"):
        await handler.taste_seed(_context(await _job(sessions), None))

    result = await _read(sessions, _reader())

    assert (result["exemplars"], result["message"]) == (1, "Library posters read: 1")
    async with sessions() as session:
        assert (await session.scalars(select(Exemplar.movie_id))).all() == [ids["alien"]]


@pytest.mark.parametrize("broken", ["file missing", "record unreadable", "movie gone"])
async def test_a_staged_set_that_cannot_be_used_is_read_again(
    sessions: async_sessionmaker[AsyncSession], library: Path, broken: str
) -> None:
    ids = await _library(sessions, library)
    await _hand_picked(sessions)
    await _read(sessions, _reader())
    expected = await _exemplars(sessions)
    paths = seed.SeedPaths.from_settings()
    async with sessions() as session:
        await session.execute(delete(Exemplar))
        if broken == "movie gone":
            await session.execute(delete(Artwork).where(Artwork.movie_id == ids["heat"]))
            await session.execute(delete(Movie).where(Movie.id == ids["heat"]))
            expected = [row for row in expected if "Heat (1995).png" not in row]
        await session.commit()
    if broken == "file missing":
        (paths.staged_dir / "Heat (1995).png").unlink()
    elif broken == "record unreadable":
        paths.record.write_text("not a record")
    if broken != "movie gone":
        # The full seed still asks for a decision about the set.
        with pytest.raises(PermanentJobError):
            await handler.taste_seed(_context(await _job(sessions), _child()))

    result = await _read(sessions, _reader())

    assert (result["reused"], result["exemplars"]) == (False, len(expected))
    assert await _exemplars(sessions) == expected and expected
    assert len(seed.load_staged_weights(paths)) == len(expected)


async def test_a_read_that_cannot_be_imported_says_so_and_can_be_repeated(
    sessions: async_sessionmaker[AsyncSession], library: Path
) -> None:
    await _library(sessions, library)
    await _hand_picked(sessions)
    paths = seed.SeedPaths.from_settings()

    async def loses_a_file(function: str, payload: dict) -> dict:
        read = await _reader()(function, payload)
        (paths.staged_dir / "Heat (1995).png").rename(library / "kept.png")
        return read

    message = r"^The library posters could not be saved\. Problems: 1 \(listed in the log\)$"
    with pytest.raises(PermanentJobError, match=message):
        await _read(sessions, loses_a_file)
    assert await _exemplars(sessions) == []

    (library / "kept.png").rename(paths.staged_dir / "Heat (1995).png")
    assert (await _read(sessions, None))["exemplars"] == 2


async def test_a_read_whose_answer_changed_meanwhile_imports_nothing(
    sessions: async_sessionmaker[AsyncSession], library: Path
) -> None:
    await _library(sessions, library)
    await _hand_picked(sessions)

    async def answer_changes(function: str, payload: dict) -> dict:
        await _hand_picked(sessions, False)
        return await _reader()(function, payload)

    with pytest.raises(JobCancelledError):
        await _read(sessions, answer_changes)
    assert await _exemplars(sessions) == []


@pytest.mark.parametrize("answer", [False, None])
async def test_a_read_whose_answer_changed_while_it_waited_reads_nothing(
    sessions: async_sessionmaker[AsyncSession],
    library: Path,
    monkeypatch: pytest.MonkeyPatch,
    answer: bool | None,
) -> None:
    await _library(sessions, library)
    await _hand_picked(sessions, answer)

    async def never(*_args: object) -> list:
        raise AssertionError("the library was loaded")

    monkeypatch.setattr(seed, "load_library", never)
    with pytest.raises(JobCancelledError):
        await _read(sessions, None)
    assert not seed.SeedPaths.from_settings().staged_set_exists()


async def test_a_poster_that_changes_during_a_read_is_said_in_the_reads_words(
    sessions: async_sessionmaker[AsyncSession], library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _library(sessions, library)
    await _hand_picked(sessions)
    planned = seed.plan_seed

    def then(change: Any) -> None:
        def plan(*args: Any) -> seed.SeedPlan:
            found = planned(*args)
            change(library / "Heat (1995)" / "poster.jpg")
            return found

        monkeypatch.setattr(seed, "plan_seed", plan)

    then(lambda poster: poster.write_bytes(b"not an image"))
    with pytest.raises(
        PermanentJobError,
        match=r"^A library poster became unreadable during the read\. Start jump start again\.$",
    ):
        await _read(sessions, _reader())
    assert cv2.imwrite(str(library / "Heat (1995)" / "poster.jpg"), _image(1))
    then(lambda poster: cv2.imwrite(str(poster), _image(9)))
    with pytest.raises(
        PermanentJobError,
        match=r"^A library poster changed during the read\. Start jump start again\.$",
    ):
        await _read(sessions, _reader())


async def test_the_preview_of_a_seed_does_not_take_a_read_for_one(
    sessions: async_sessionmaker[AsyncSession], library: Path
) -> None:
    await _library(sessions, library)
    async with sessions() as session:
        read, created = await handler.add_read(session)
        await session.commit()
        assert created and read.priority > 0
        assert await handler.in_flight(session)
        assert (await handler.preview(session)).job is None
