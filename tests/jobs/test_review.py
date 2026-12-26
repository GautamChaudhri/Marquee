"""Review: feedback with the deploy and the rebuild it calls for, in one commit."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import io
import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import delete, func, literal_column, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee.artwork import deploy
from marquee.config import settings
from marquee.db import engine as db_engine_module
from marquee.db.engine import create_session_factory
from marquee.db.models import (
    Deployment,
    Exemplar,
    Job,
    Movie,
    PosterRun,
    PreferenceEvent,
    RunCandidate,
    TasteProfile,
)
from marquee.jobs import queue, review
from marquee.jobs.handlers import poster_write
from marquee.jobs.registry import JobContext, JobKind
from marquee.jobs.worker import Worker
from marquee.taste import exemplars, feedback, rebuild

pytestmark = pytest.mark.db
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


@pytest.fixture
def sessions(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    return tmp_path / "data"


@pytest.fixture(autouse=True)
async def registered_profile(sessions: async_sessionmaker[AsyncSession]) -> None:
    """A taste profile was built here, so a changed set of training posters is rebuilt from.
    A test of an installation that never had one deletes the row."""
    async with sessions() as session:
        session.add(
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
        await session.commit()


async def _run(
    sessions: async_sessionmaker[AsyncSession],
    radarr_id: int = 1,
    *,
    posters: str = "poster",
    **movie: object,
) -> dict[str, int]:
    async with sessions() as session:
        row = Movie(
            radarr_id=radarr_id,
            title="Dunkirk",
            sort_title="dunkirk",
            year=2017,
            radarr_path="/radarr/Dunkirk (2017)",
            has_file=True,
            last_seen_at=NOW,
            **movie,
        )
        session.add(row)
        await session.flush()
        run = PosterRun(
            movie_id=row.id,
            state="completed",
            run_folder=f"{radarr_id:08d}-dunkirk",
            started_at=NOW,
        )
        session.add(run)
        await session.flush()
        folder = settings.runs_dir / run.run_folder
        folder.mkdir(parents=True)
        ids = {"movie": row.id, "run": run.id}
        ledger = []
        for n in (1, 2, 3):
            data = f"{posters} {n}".encode()
            (folder / f"r{n}.jpg").write_bytes(data)
            candidate = RunCandidate(
                run_id=run.id,
                source_file=f"r{n}.jpg",
                sha256=hashlib.sha256(data).hexdigest(),
                rank=n,
                final_score=1 - n / 10,
                is_pick=n == 1,
            )
            session.add(candidate)
            await session.flush()
            ids[f"r{n}"] = candidate.id
            ledger.append({"orig_filename": f"r{n}.jpg", "normalized_features": {"knn_sim": n}})
        (folder / "pipeline_run.json").write_text(
            json.dumps({"diagnostic_ledger": {"candidates": ledger}})
        )
        await session.commit()
    return ids


async def _count(sessions: async_sessionmaker[AsyncSession], model: type) -> int:
    async with sessions() as session:
        return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def test_a_pick_queues_its_deploy_and_a_rebuild(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    ids = await _run(sessions)
    async with sessions() as session:
        result = await review.submit(
            session,
            run_id=ids["run"],
            action="override",
            candidate_id=ids["r2"],
            idempotency_key="k",
        )
        revision = await exemplars.revision(session)
    assert result.created and result.deploy_note is None
    assert result.deploy_job is not None and result.rebuild_job is not None
    assert result.deploy_job.payload == {
        "candidate_id": ids["r2"],
        "initiated_by": "owner",
        "movie_id": ids["movie"],
        "event_id": result.outcome.event.id,
    }
    assert result.rebuild_job.payload == {
        "revision": revision,
        "force": False,
        "event_id": result.outcome.event.id,
    }
    assert result.rebuild_job.dedupe_key == f"taste_rebuild:{revision}"
    assert await _count(sessions, PreferenceEvent) == 1  # committed
    assert await _count(sessions, Job) == 2

    async with sessions() as session:
        again = await review.submit(
            session,
            run_id=ids["run"],
            action="override",
            candidate_id=ids["r2"],
            idempotency_key="k",
        )
    assert not again.created
    assert again.outcome.event.id == result.outcome.event.id
    assert (again.deploy_job.id, again.rebuild_job.id) == (  # type: ignore[union-attr]
        result.deploy_job.id,
        result.rebuild_job.id,
    )
    assert await _count(sessions, Job) == 2


async def test_no_deploy_and_no_rebuild_when_not_called_for(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    ids = await _run(sessions)
    async with sessions() as session:
        result = await review.submit(
            session, run_id=ids["run"], action="approval", idempotency_key="a", deploy=False
        )
    assert result.deploy_job is None and result.rebuild_job is not None
    async with sessions() as session:
        # A second approval (the movie now has a positive) changes no exemplar.
        await session.execute(PosterRun.__table__.update().values(state="completed"))
        again = await review.submit(
            session, run_id=ids["run"], action="approval", idempotency_key="b"
        )
    assert again.rebuild_job is None and again.deploy_job is not None


async def test_a_refused_deploy_keeps_the_feedback(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    ids = await _run(sessions, is_present=False)
    async with sessions() as session:
        result = await review.submit(
            session, run_id=ids["run"], action="rank", order=[ids["r3"]], idempotency_key="k"
        )
    assert result.deploy_job is None
    assert result.deploy_note is not None and "has no movie folder" in result.deploy_note
    assert await _count(sessions, PreferenceEvent) == 1
    async with sessions() as session:
        positive = await exemplars.active_positive(session, ids["movie"])
    assert positive is not None and positive.source_file == "r3.jpg"


async def test_a_refusal_writes_nothing(sessions: async_sessionmaker[AsyncSession]) -> None:
    ids = await _run(sessions)
    async with sessions() as session:
        with pytest.raises(feedback.FeedbackRefusedError):
            await review.submit(session, run_id=ids["run"], action="override", idempotency_key="k")
    assert await _count(sessions, PreferenceEvent) == 0
    assert await _count(sessions, Job) == 0


async def test_a_revoke_queues_a_rebuild(sessions: async_sessionmaker[AsyncSession]) -> None:
    ids = await _run(sessions)
    async with sessions() as session:
        picked = await review.submit(
            session,
            run_id=ids["run"],
            action="override",
            candidate_id=ids["r3"],
            idempotency_key="k",
        )
    async with sessions() as session:
        undone = await review.revoke(session, event_id=picked.outcome.event.id)
        empty = await exemplars.revision(session)
    assert undone.created and undone.deploy_job is None
    assert undone.rebuild_job is not None and undone.rebuild_job.payload["revision"] == empty
    async with sessions() as session:
        states = list(await session.scalars(select(Exemplar.state)))
    assert states == ["revoked"]
    async with sessions() as session:
        again = await review.revoke(session, event_id=picked.outcome.event.id)
    assert not again.created and again.rebuild_job is not None
    assert again.rebuild_job.id == undone.rebuild_job.id


async def test_a_removal_queues_a_rebuild_and_no_deploy(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.config import pipeline_settings

    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", 0)
    ids = await _run(sessions)
    async with sessions() as session:
        picked = await review.submit(
            session,
            run_id=ids["run"],
            action="override",
            candidate_id=ids["r3"],
            idempotency_key="k",
            deploy=False,
        )
    (made,) = picked.outcome.changes.created
    async with sessions() as session:
        removed = await review.remove(session, exemplar_id=made.id, idempotency_key="rm")
        empty = await exemplars.revision(session)
    assert removed.created and removed.deploy_job is None and removed.deploy_note is None
    assert removed.rebuild_job is not None and removed.rebuild_job.payload["revision"] == empty
    assert removed.rebuild_job.payload["event_id"] == removed.outcome.event.id
    async with sessions() as session:
        assert list(await session.scalars(select(Exemplar.state))) == ["removed"]
    async with sessions() as session:
        again = await review.remove(session, exemplar_id=made.id, idempotency_key="rm")
    assert not again.created and again.rebuild_job is not None
    assert again.rebuild_job.id == removed.rebuild_job.id
    async with sessions() as session:
        undone = await review.revoke(session, event_id=removed.outcome.event.id)
    assert undone.rebuild_job is not None and undone.deploy_job is None
    async with sessions() as session:
        assert list(await session.scalars(select(Exemplar.state))) == ["active"]
    assert await _count(sessions, Deployment) == 0


async def test_a_refused_removal_writes_nothing(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    ids = await _run(sessions)
    async with sessions() as session:
        picked = await review.submit(
            session,
            run_id=ids["run"],
            action="override",
            candidate_id=ids["r3"],
            idempotency_key="k",
            deploy=False,
        )
    jobs = await _count(sessions, Job)
    (made,) = picked.outcome.changes.created
    async with sessions() as session:
        with pytest.raises(
            feedback.FeedbackRefusedError, match="At least 30 liked training posters are required"
        ):
            await review.remove(session, exemplar_id=made.id, idempotency_key="rm")
    assert await _count(sessions, PreferenceEvent) == 1
    assert await _count(sessions, Job) == jobs


async def test_no_first_profile_is_queued_below_the_minimum(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.config import pipeline_settings

    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", 2)
    async with sessions() as session:
        await session.execute(delete(TasteProfile))
        await session.commit()
    first, second = await _run(sessions), await _run(sessions, radarr_id=2)

    async def choose(ids: dict[str, int], key: str) -> review.ReviewResult:
        async with sessions() as session:
            return await review.submit(
                session,
                run_id=ids["run"],
                action="override",
                candidate_id=ids["r2"],
                idempotency_key=key,
                deploy=False,
            )

    one = await choose(first, "one")
    assert one.outcome.revision_changed and one.rebuild_job is None
    two = await choose(second, "two")  # the one that makes the minimum
    assert two.rebuild_job is not None and two.rebuild_job.priority > 0
    async with sessions() as session:
        undone = await review.revoke(session, event_id=two.outcome.event.id)
    assert undone.outcome.revision_changed and undone.rebuild_job is None

    # A profile that was registered and lost its file is rebuilt from what there is.
    async with sessions() as session:
        session.add(
            TasteProfile(
                sha256="c" * 64,
                revision="d" * 64,
                source="rebuild",
                positives=2,
                negatives=0,
                positive_movie_ids=[],
                file_name=f"{'c' * 64}.npz",
            )
        )
        await session.commit()
        lost = await review.revoke(session, event_id=one.outcome.event.id)
    assert lost.rebuild_job is not None and lost.rebuild_job.priority == 0


@pytest.fixture
async def no_profile(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An installation that never had a taste profile, whose first one needs two posters."""
    from marquee.config import pipeline_settings

    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", 2)
    async with sessions() as session:
        await session.execute(delete(TasteProfile))
        await session.commit()


@pytest.mark.usefixtures("no_profile")
async def test_two_answers_at_once_that_make_the_minimum_queue_the_first_profile(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await _run(sessions)
    # Its own posters: two answers at once that keep the very same file can fail each other.
    second = await _run(sessions, radarr_id=2, posters="another poster")
    both_recorded = asyncio.Barrier(2)
    record = feedback.record

    async def together(*args: Any, **kwargs: Any) -> feedback.Outcome:
        """Both answers are recorded, neither committed, before either counts."""
        outcome = await record(*args, **kwargs)
        async with asyncio.timeout(30):
            await both_recorded.wait()
        return outcome

    monkeypatch.setattr(feedback, "record", together)
    results = await asyncio.gather(
        *(
            _answer(sessions, ids["run"], key, deploy=False)
            for ids, key in ((first, "one"), (second, "two"))
        )
    )
    (job,) = [result.rebuild_job for result in results if result.rebuild_job is not None]
    (note,) = [result.rebuild_note for result in results if result.rebuild_note is not None]
    assert note == "Liked posters: 1 of 2 required"
    async with sessions() as session:
        # It builds the set as it is now, with both posters in it.
        assert job.payload["revision"] == await exemplars.revision(session)
        assert await feedback.active_positive_count(session) == 2


@pytest.mark.usefixtures("no_profile")
async def test_an_unranked_choice_counts_toward_the_first_profile(
    sessions: async_sessionmaker[AsyncSession], unranked_run: Callable[..., Any]
) -> None:
    movies = [(await _run(sessions, radarr_id=n))["movie"] for n in (1, 2)]
    runs_of = [await _unranked(sessions, unranked_run, movie_id) for movie_id in movies]
    results = [
        await _answer(
            sessions,
            ids["run"],
            f"k{ids['run']}",
            action="select",
            candidate_id=ids["one-a.jpg"],
            deploy=False,
        )
        for ids in runs_of
    ]
    below, at = results
    assert (below.rebuild_job, below.rebuild_note) == (None, "Liked posters: 1 of 2 required")
    assert at.rebuild_job is not None and at.rebuild_note is None
    assert at.rebuild_job.payload["revision"] == at.outcome.revision_after


async def test_undoing_a_select_recorded_before_it_taught_changes_and_queues_nothing(
    sessions: async_sessionmaker[AsyncSession], unranked_run: Callable[..., Any]
) -> None:
    ids = await _unranked(sessions, unranked_run, (await _run(sessions))["movie"])
    async with sessions() as session:
        run = await session.get(PosterRun, ids["run"])
        assert run is not None
        old = PreferenceEvent(
            movie_id=run.movie_id,
            run_id=run.id,
            action="select",
            chosen_source_file="one-a.jpg",
            idempotency_key="old",
            exposed=[],
            context={},
            created_at=NOW,
        )
        session.add(old)
        await session.commit()
        undone = await review.revoke(session, event_id=old.id)
    changes = undone.outcome.changes
    assert undone.outcome.event.revokes_event_id == old.id
    assert (changes.created, changes.ended, changes.reactivated) == ([], [], [])
    assert (undone.rebuild_job, undone.rebuild_note) == (None, None)


# ── While the library's posters are being read ────────────────────────────


@pytest.mark.parametrize("state", ["queued", "running"])
@pytest.mark.usefixtures("no_profile")
async def test_an_answer_that_teaches_is_refused_while_the_library_is_read(
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    unranked_run: Callable[..., Any],
    state: str,
) -> None:
    from marquee.config import pipeline_settings
    from marquee.jobs.handlers.taste_seed import add_seed

    # So that removing the only training poster is not refused for its own reason.
    monkeypatch.setattr(pipeline_settings, "TASTE_SEEDING_MIN_POSTERS", 0)
    earlier = await _run(sessions)
    made = await _answer(sessions, earlier["run"], "earlier", deploy=False)
    waiting = await _run(sessions, radarr_id=2)
    unranked = await _unranked(sessions, unranked_run, (await _run(sessions, radarr_id=3))["movie"])
    async with sessions() as session:
        read, _ = await add_seed(session)
        read.state = state
        await session.commit()
        exemplar_id = await session.scalar(select(Exemplar.id))
    assert exemplar_id is not None
    before = [await _count(sessions, model) for model in (PreferenceEvent, Exemplar, Job)]

    async def refused(call: Callable[[AsyncSession], Any]) -> None:
        async with sessions() as session:
            with pytest.raises(feedback.FeedbackRefusedError) as caught:
                await call(session)
        assert str(caught.value) == "Not recorded: Library posters are being read"

    await refused(
        lambda s: review.submit(s, run_id=waiting["run"], action="approval", idempotency_key="a")
    )
    await refused(
        lambda s: review.submit(
            s,
            run_id=unranked["run"],
            action="select",
            candidate_id=unranked["one-a.jpg"],
            idempotency_key="b",
        )
    )
    await refused(lambda s: review.revoke(s, event_id=made.outcome.event.id))
    await refused(lambda s: review.remove(s, exemplar_id=exemplar_id, idempotency_key="c"))
    assert [await _count(sessions, m) for m in (PreferenceEvent, Exemplar, Job)] == before
    # What an answer sent twice recorded the first time is still answered.
    again = await _answer(sessions, earlier["run"], "earlier", deploy=False)
    assert not again.created

    # A dismiss makes and ends no training poster, so it and its undo go through.
    dismissed = await _answer(sessions, unranked["run"], "d", action="dismiss")
    async with sessions() as session:
        undone = await review.revoke(session, event_id=dismissed.outcome.event.id)
    assert undone.created

    async with sessions() as session:
        await session.execute(
            update(Job).where(Job.kind == "taste_seed").values(state="failed", finished_at=NOW)
        )
        await session.commit()
    assert (await _answer(sessions, waiting["run"], "a", deploy=False)).created


async def test_with_a_profile_no_answer_is_refused_for_a_seed_job(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    from marquee.jobs.handlers.taste_seed import add_seed

    ids = await _run(sessions)
    async with sessions() as session:
        await add_seed(session)
        await session.commit()
    answered = await _answer(sessions, ids["run"], "a", deploy=False)
    assert answered.created
    async with sessions() as session:
        assert (await review.revoke(session, event_id=answered.outcome.event.id)).created


@pytest.mark.usefixtures("no_profile")
async def test_an_answer_refused_while_the_library_is_read_did_nothing_to_files(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    """A refusal rolls the records back, and cannot bring a file back: so it comes first."""
    from marquee.jobs.handlers.taste_seed import add_read

    ids, other = await _run(sessions), await _run(sessions, radarr_id=2, posters="another")
    chosen = await _answer(sessions, ids["run"], "a")
    assert chosen.deploy_job is not None
    fetched = poster_write._staged_path(chosen.deploy_job.id)
    fetched.parent.mkdir(parents=True, exist_ok=True)
    fetched.write_bytes(b"the original, fetched by an attempt that failed")
    kept = sorted(settings.exemplars_dir.iterdir())
    async with sessions() as session:
        await add_read(session)
        await session.commit()

    async with sessions() as session:
        with pytest.raises(feedback.FeedbackRefusedError, match="^Not recorded: Library"):
            await review.revoke(session, event_id=chosen.outcome.event.id)
    with pytest.raises(feedback.FeedbackRefusedError, match="^Not recorded: Library"):
        await _answer(sessions, other["run"], "b")

    assert fetched.is_file() and sorted(settings.exemplars_dir.iterdir()) == kept
    async with sessions() as session:
        assert (await session.get_one(Job, chosen.deploy_job.id)).state == "queued"


@pytest.mark.usefixtures("no_profile")
async def test_a_read_queued_while_an_answer_waits_for_another_is_seen(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.jobs.handlers.taste_seed import add_read

    ids = await _run(sessions)
    wait = rebuild.lock_first_profile

    async def meanwhile(session: AsyncSession) -> None:
        await wait(session)
        async with sessions() as other:
            await add_read(other)
            await other.commit()

    monkeypatch.setattr(rebuild, "lock_first_profile", meanwhile)
    with pytest.raises(feedback.FeedbackRefusedError, match="^Not recorded: Library"):
        await _answer(sessions, ids["run"], "a", deploy=False)
    assert await _count(sessions, PreferenceEvent) == await _count(sessions, Exemplar) == 0


# ── Two picks in quick succession ─────────────────────────────────────────


def _jpeg(colour: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (500, 750), colour).save(out, format="JPEG")
    return out.getvalue()


ORIGINALS = {
    "r1.jpg": _jpeg((200, 0, 0)),
    "r2.jpg": _jpeg((0, 200, 0)),
    "r3.jpg": _jpeg((0, 0, 200)),
}


@pytest.fixture
def movie_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, database_url: str) -> Path:
    """The movie's folder in tmp_path, the write handlers on the test database, and TMDB
    faked: each candidate's original is a distinct JPEG."""
    root = tmp_path / "movies"
    folder = root / "Dunkirk (2017)"
    folder.mkdir(parents=True)
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [root])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [PurePosixPath("/radarr")])
    real = db_engine_module.create_engine
    monkeypatch.setattr(poster_write, "create_engine", lambda url=None: real(database_url))

    async def fake_fetch(
        source: deploy.SourceRef, client: object = None, proxy: object = None
    ) -> bytes:
        return ORIGINALS[source.source_file]

    monkeypatch.setattr(deploy, "fetch_original", fake_fetch)
    return folder


async def _no_rebuild(ctx: JobContext) -> dict[str, Any]:
    return {"skipped": "not in this test"}


async def _drain_writes(database_url: str) -> None:
    """A worker that runs what is queued and exits; rebuilds are stubbed out."""
    kinds = (
        poster_write.POSTER_DEPLOY,
        poster_write.POSTER_RESTORE,
        JobKind("taste_rebuild", "gpu", handler=_no_rebuild),
    )
    worker = Worker(
        registry={kind.name: kind for kind in kinds},
        database_url=database_url,
        schedules=(),
        drain=True,
        poll_s=0.2,
        stop_grace_s=2.0,
        gpu_idle_s=60.0,
    )
    await asyncio.wait_for(worker.run(), 30)


async def test_an_owners_pick_beats_a_policy_deploy_queued_after_it(
    sessions: async_sessionmaker[AsyncSession],
    movie_folder: Path,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner picks; a run's policy deploy of the pick is queued next. The worker runs
    the owner's first (the older job) and must write it; the policy's must then step aside
    rather than write the engine's pick over the owner's choice."""
    monkeypatch.setattr(settings, "DEPLOY_POLICY", "all")
    ids = await _run(sessions)
    async with sessions() as session:
        owners = await review.submit(
            session,
            run_id=ids["run"],
            action="override",
            candidate_id=ids["r2"],
            idempotency_key="a",
        )
    async with sessions() as session:
        policy, created = await poster_write.enqueue_deploy(
            session, ids["r1"], initiated_by="policy"
        )
    assert owners.deploy_job is not None and created and policy.id > owners.deploy_job.id

    await _drain_writes(database_url)

    assert (movie_folder / "poster.jpg").read_bytes() == ORIGINALS["r2.jpg"]
    async with sessions() as session:
        done = await session.get(Job, policy.id)
        written = list(await session.scalars(select(Deployment)))
    assert done is not None and done.result["skipped"] == f"Replaced by job {owners.deploy_job.id}"
    assert [(row.candidate_id, row.initiated_by) for row in written] == [(ids["r2"], "owner")]


async def test_two_picks_while_nothing_runs_deploy_the_second(
    sessions: async_sessionmaker[AsyncSession], movie_folder: Path, database_url: str
) -> None:
    ids = await _run(sessions)
    async with sessions() as session:
        first = await review.submit(
            session,
            run_id=ids["run"],
            action="override",
            candidate_id=ids["r2"],
            idempotency_key="a",
        )
    async with sessions() as session:
        second = await review.submit(
            session,
            run_id=ids["run"],
            action="override",
            candidate_id=ids["r3"],
            idempotency_key="b",
        )
    assert first.deploy_job is not None and second.deploy_job is not None
    # Each event names its own deploy, never an older one.
    assert second.deploy_job.id > first.deploy_job.id
    assert second.deploy_job.payload["event_id"] == second.outcome.event.id
    assert second.deploy_job.payload["candidate_id"] == ids["r3"]

    await _drain_writes(database_url)

    assert (movie_folder / "poster.jpg").read_bytes() == ORIGINALS["r3.jpg"]
    async with sessions() as session:
        older = await session.get(Job, first.deploy_job.id)
        newer = await session.get(Job, second.deploy_job.id)
        written = list(await session.scalars(select(Deployment)))
    assert older is not None and newer is not None
    assert (older.state, newer.state) == ("succeeded", "succeeded")
    assert older.result["skipped"] == f"Replaced by job {newer.id}"
    assert newer.result["outcome"] == "written"
    assert [row.candidate_id for row in written] == [ids["r3"]]
    async with sessions() as session:
        positive = await exemplars.active_positive(session, ids["movie"])
    assert positive is not None and positive.source_file == "r3.jpg"


# ── Undo while the write is pending ───────────────────────────────────────


@pytest.fixture
def slow_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed attempt waits an hour: a drained worker leaves the job queued for its retry."""
    monkeypatch.setattr(queue, "_backoff", lambda: literal_column("interval '1 hour'"))


async def _choose(
    sessions: async_sessionmaker[AsyncSession], ids: dict[str, int], which: str, key: str
) -> review.ReviewResult:
    async with sessions() as session:
        result = await review.submit(
            session,
            run_id=ids["run"],
            action="override",
            candidate_id=ids[which],
            idempotency_key=key,
        )
    assert result.deploy_job is not None
    return result


async def _job(sessions: async_sessionmaker[AsyncSession], job_id: int) -> Job:
    async with sessions() as session:
        job = await session.get(Job, job_id)
        assert job is not None
        return job


async def _due_now(sessions: async_sessionmaker[AsyncSession], job_id: int) -> None:
    async with sessions() as session:
        await session.execute(update(Job).where(Job.id == job_id).values(run_after=func.now()))
        await session.commit()


@pytest.mark.usefixtures("slow_retry")
async def test_an_undo_cancels_a_write_waiting_for_its_retry(
    sessions: async_sessionmaker[AsyncSession],
    movie_folder: Path,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Choose, let the write fail once, undo, mend the folder: the poster stays."""
    (movie_folder / "poster.jpg").write_bytes(ORIGINALS["r1.jpg"])
    ids = await _run(sessions)
    real_write = deploy.write_file

    def refused(target: deploy.Target, data: bytes, mode: int) -> None:
        raise OSError(errno.EROFS, "Read-only file system", str(target.poster_path))

    monkeypatch.setattr(deploy, "write_file", refused)
    chosen = await _choose(sessions, ids, "r2", "k")
    assert chosen.deploy_job is not None
    job_id = chosen.deploy_job.id
    await _drain_writes(database_url)
    waiting = await _job(sessions, job_id)
    assert (waiting.state, waiting.attempt) == ("queued", 1)
    assert waiting.error == (
        "The folder of Dunkirk (2017) is read-only, so its poster cannot be deployed"
    )

    async with sessions() as session:
        await review.revoke(session, event_id=chosen.outcome.event.id)
    assert (await _job(sessions, job_id)).state == "cancelled"
    monkeypatch.setattr(deploy, "write_file", real_write)
    await _due_now(sessions, job_id)
    await _drain_writes(database_url)
    assert (movie_folder / "poster.jpg").read_bytes() == ORIGINALS["r1.jpg"]

    # Retried by hand on the Activity page, it still writes nothing.
    async with sessions() as session:
        await queue.retry(session, job_id)
    await _drain_writes(database_url)
    assert (await _job(sessions, job_id)).state == "cancelled"
    assert (movie_folder / "poster.jpg").read_bytes() == ORIGINALS["r1.jpg"]
    assert await _count(sessions, Deployment) == 0
    assert list(settings.deploy_staging_dir.glob("*")) == []


async def test_an_undo_while_the_write_runs_stops_it_before_the_folder_changes(
    sessions: async_sessionmaker[AsyncSession],
    movie_folder: Path,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The race: the job has started (it is fetching the original) when the owner undoes."""
    (movie_folder / "poster.jpg").write_bytes(ORIGINALS["r1.jpg"])
    ids = await _run(sessions)
    fetching, undone = asyncio.Event(), asyncio.Event()

    async def slow_fetch(
        source: deploy.SourceRef, client: object = None, proxy: object = None
    ) -> bytes:
        fetching.set()
        await undone.wait()
        return ORIGINALS[source.source_file]

    monkeypatch.setattr(deploy, "fetch_original", slow_fetch)
    chosen = await _choose(sessions, ids, "r2", "k")
    assert chosen.deploy_job is not None
    worker = asyncio.create_task(_drain_writes(database_url))
    await asyncio.wait_for(fetching.wait(), 20)
    async with sessions() as session:
        await review.revoke(session, event_id=chosen.outcome.event.id)
    undone.set()
    await worker

    assert (movie_folder / "poster.jpg").read_bytes() == ORIGINALS["r1.jpg"]
    assert (await _job(sessions, chosen.deploy_job.id)).state == "cancelled"
    assert await _count(sessions, Deployment) == 0


async def test_an_undo_waits_for_a_write_that_is_changing_the_folder(
    sessions: async_sessionmaker[AsyncSession],
    movie_folder: Path,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other side of the race: once the file is being replaced, the undo comes after it.
    The write is recorded, so it can be restored."""
    ids = await _run(sessions)
    loop = asyncio.get_running_loop()
    writing, go_on = asyncio.Event(), threading.Event()
    real_write = deploy.write_file

    def slow_write(target: deploy.Target, data: bytes, mode: int) -> None:
        loop.call_soon_threadsafe(writing.set)
        assert go_on.wait(20)
        real_write(target, data, mode)

    monkeypatch.setattr(deploy, "write_file", slow_write)
    chosen = await _choose(sessions, ids, "r2", "k")
    assert chosen.deploy_job is not None
    worker = asyncio.create_task(_drain_writes(database_url))
    await asyncio.wait_for(writing.wait(), 20)

    async def undo() -> None:
        async with sessions() as session:
            await review.revoke(session, event_id=chosen.outcome.event.id)

    undoing = asyncio.create_task(undo())
    done, _ = await asyncio.wait([undoing], timeout=0.5)
    assert not done  # it waits for the file to be in place
    go_on.set()
    await undoing
    await worker
    assert (movie_folder / "poster.jpg").read_bytes() == ORIGINALS["r2.jpg"]
    assert await _count(sessions, Deployment) == 1


async def test_undoing_the_second_choice_leaves_the_first_to_be_written(
    sessions: async_sessionmaker[AsyncSession], movie_folder: Path, database_url: str
) -> None:
    ids = await _run(sessions)
    await _choose(sessions, ids, "r2", "a")
    second = await _choose(sessions, ids, "r3", "b")
    async with sessions() as session:
        await review.revoke(session, event_id=second.outcome.event.id)
    await _drain_writes(database_url)
    assert (movie_folder / "poster.jpg").read_bytes() == ORIGINALS["r2.jpg"]


# ── A folder that cannot be written ───────────────────────────────────────


async def test_a_choice_for_a_folder_that_cannot_be_written_is_refused(
    sessions: async_sessionmaker[AsyncSession],
    movie_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = await _run(sessions)

    async def choose(**values: Any) -> review.ReviewResult:
        async with sessions() as session:
            return await review.submit(
                session, run_id=ids["run"], idempotency_key="k", **{"action": "approval", **values}
            )

    movie_folder.chmod(0o555)
    try:
        with pytest.raises(feedback.FeedbackRefusedError) as refused:
            await choose()
    finally:
        movie_folder.chmod(0o755)
    assert str(refused.value) == (
        "Marquee has no permission to write to the folder of Dunkirk (2017)"
    )
    with monkeypatch.context() as patched:
        patched.setattr(deploy, "mount_read_only", lambda folder: True)
        with pytest.raises(feedback.FeedbackRefusedError) as refused:
            await choose()
        assert str(refused.value) == (
            "The folder of Dunkirk (2017) is read-only, so its poster cannot be deployed"
        )
        # Nothing was recorded: the run still waits for its answer.
        assert await _count(sessions, PreferenceEvent) == 0
        assert await _count(sessions, Job) == 0
        # An answer that writes no poster needs no folder.
        assert (await choose(action="reject")).created
    # Once the folder is mended the same run can be answered.
    async with sessions() as session:
        later = await review.submit(
            session, run_id=ids["run"], action="approval", idempotency_key="later"
        )
    assert later.deploy_job is not None


# ── An answer replaces the movie's older runs ─────────────────────────────


async def _add_run(
    sessions: async_sessionmaker[AsyncSession],
    movie_id: int,
    *,
    state: str = "completed",
    masked: bool = False,
) -> dict[str, Any]:
    """Another run of the movie, newer than every run before it, with three ranked
    candidates and their files when it completed."""
    async with sessions() as session:
        run = PosterRun(
            movie_id=movie_id, state=state, run_folder="pending", started_at=NOW, masked=masked
        )
        session.add(run)
        await session.flush()
        run.run_folder = f"{run.id:08d}-dunkirk"
        folder = settings.runs_dir / run.run_folder
        folder.mkdir(parents=True)
        ids: dict[str, Any] = {"run": run.id, "folder": run.run_folder}
        ledger = []
        for n in (1, 2, 3):
            data = f"poster {n} of run {run.id}".encode()
            (folder / f"r{n}.jpg").write_bytes(data)
            candidate = RunCandidate(
                run_id=run.id,
                source_file=f"r{n}.jpg",
                sha256=hashlib.sha256(data).hexdigest(),
                rank=n if state == "completed" else None,
                final_score=1 - n / 10,
                is_pick=state == "completed" and n == 1,
            )
            session.add(candidate)
            await session.flush()
            ids[f"r{n}"] = candidate.id
            ledger.append({"orig_filename": f"r{n}.jpg", "normalized_features": {"knn_sim": n}})
        (folder / "pipeline_run.json").write_text(
            json.dumps({"diagnostic_ledger": {"candidates": ledger}})
        )
        await session.commit()
    return ids


async def _run_ids(sessions: async_sessionmaker[AsyncSession]) -> set[int]:
    async with sessions() as session:
        return set(await session.scalars(select(PosterRun.id)))


async def _answer(
    sessions: async_sessionmaker[AsyncSession], run_id: int, key: str, **values: Any
) -> review.ReviewResult:
    async with sessions() as session:
        return await review.submit(
            session,
            run_id=run_id,
            action=values.pop("action", "approval"),
            idempotency_key=key,
            **values,
        )


def _swept(report: Any) -> list[int]:
    return [int(item.name.split()[1]) for item in report.items if item.rule == "runs"]


async def _sweep(monkeypatch: pytest.MonkeyPatch, sessions: async_sessionmaker[AsyncSession]):
    from marquee.maintenance import retention

    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    async with sessions() as session:
        return await retention.run(session)


async def test_an_answer_deletes_the_movies_older_runs_and_nothing_else(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await _run(sessions)
    movie = first["movie"]
    failed = await _add_run(sessions, movie, state="failed")
    masked = await _add_run(sessions, movie, masked=True)
    running = await _add_run(sessions, movie, state="running")
    newest = await _add_run(sessions, movie)
    async with sessions() as session:
        other = Movie(
            radarr_id=2,
            title="Heat",
            sort_title="heat",
            radarr_path="/radarr/Heat (1995)",
            has_file=True,
            last_seen_at=NOW,
        )
        session.add(other)
        await session.commit()
        other_id = other.id
    other_run = await _add_run(sessions, other_id)

    result = await _answer(sessions, newest["run"], "k")

    assert result.created and result.deploy_job is not None
    left = await _run_ids(sessions)
    assert left == {masked["run"], running["run"], newest["run"], other_run["run"]}
    async with sessions() as session:
        candidate_runs = set(await session.scalars(select(RunCandidate.run_id)))
    assert candidate_runs == left
    assert not (settings.runs_dir / "00000001-dunkirk").exists()
    assert not (settings.runs_dir / failed["folder"]).exists()
    for kept in (masked, running, newest, other_run):
        assert (settings.runs_dir / kept["folder"] / "r1.jpg").is_file()

    # The running run ends without an answer; the sweep removes it then, not before.
    async with sessions() as session:
        await session.execute(
            PosterRun.__table__.update()
            .where(PosterRun.id == running["run"])
            .values(state="failed", finished_at=NOW)
        )
        await session.commit()
    report = await _sweep(monkeypatch, sessions)
    assert _swept(report) == [running["run"]]
    assert (await _sweep(monkeypatch, sessions)).items == []


async def test_records_that_named_an_older_run_survive_and_still_work(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    from marquee.taste import agreement

    first = await _run(sessions)
    movie = first["movie"]
    old = await _answer(sessions, first["run"], "k1", action="override", candidate_id=first["r2"])
    async with sessions() as session:
        made = (
            await session.scalars(select(Exemplar).where(Exemplar.event_id == old.outcome.event.id))
        ).one()
        session.add(
            Deployment(
                movie_id=movie,
                artwork_kind="poster",
                action="deploy",
                initiated_by="owner",
                run_id=first["run"],
                candidate_id=first["r2"],
                file_name="poster.jpg",
                new_sha256="a" * 64,
                new_size_bytes=1,
            )
        )
        await session.commit()
        old_exemplar, old_image = made.id, settings.exemplars_dir / made.file_name
        # Its deploy ran (a queued one would keep the run for the sweep).
        assert old.deploy_job is not None
        await session.execute(
            Job.__table__.update()
            .where(Job.id == old.deploy_job.id)
            .values(state="succeeded", finished_at=NOW)
        )
        await session.commit()
    newest = await _add_run(sessions, movie)

    latest = await _answer(sessions, newest["run"], "k2")

    assert await _run_ids(sessions) == {newest["run"]}
    async with sessions() as session:
        old_event = await session.get(PreferenceEvent, old.outcome.event.id)
        deployment = await session.scalar(select(Deployment))
        assert old_event is not None and old_event.run_id is None
        assert old_event.exposed and old_event.chosen_source_file == "r2.jpg"
        assert deployment is not None
        assert (deployment.run_id, deployment.candidate_id) == (None, None)
        # The residual trains from the events' own copies of what was shown, and agreement
        # counts both answers: neither reads a run.
        rows = await feedback.residual_events(session)
        assert [r.exposed_candidates for r in rows][0] == old_event.exposed
        counted = (await agreement.agreement(session)).to_dict()
        assert sum(counted[k]["reviewed"] for k in ("blind", "not_blind", "unknown")) == 2
    # The exemplar made from the deleted run keeps its own copy of the image.
    assert old_image.is_file()

    # Undoing the newest answer brings back what it ended, with no run to read.
    async with sessions() as session:
        undone = await review.revoke(session, event_id=latest.outcome.event.id)
    assert undone.created
    async with sessions() as session:
        back = await session.get(Exemplar, old_exemplar)
        assert back is not None and back.state == "active"
    assert old_image.is_file()


async def test_a_run_a_deploy_still_needs_waits_for_the_sweep(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await _run(sessions)
    async with sessions() as session:
        deploy_job, _ = await poster_write.enqueue_deploy(session, first["r3"])
    newest = await _add_run(sessions, first["movie"])

    await _answer(sessions, newest["run"], "k", deploy=False)

    assert await _run_ids(sessions) == {first["run"], newest["run"]}
    assert _swept(await _sweep(monkeypatch, sessions)) == []
    async with sessions() as session:
        await session.execute(
            Job.__table__.update()
            .where(Job.id == deploy_job.id)
            .values(state="succeeded", finished_at=NOW)
        )
        await session.commit()
    report = await _sweep(monkeypatch, sessions)
    assert _swept(report) == [first["run"]]
    assert await _run_ids(sessions) == {newest["run"]}


async def test_a_deletion_that_fails_leaves_the_answer_and_the_sweep_finishes(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    from marquee.artwork import runs

    first = await _run(sessions)
    newest = await _add_run(sessions, first["movie"])
    real = runs.remove_superseded

    async def broken(session: AsyncSession, movie_id: int) -> list[int]:
        raise OSError("the share went away")

    monkeypatch.setattr(runs, "remove_superseded", broken)
    result = await _answer(sessions, newest["run"], "k")

    assert result.created
    assert result.deploy_job is not None and result.rebuild_job is not None
    assert await _count(sessions, PreferenceEvent) == 1
    assert await _count(sessions, Job) == 2
    assert await _run_ids(sessions) == {first["run"], newest["run"]}

    monkeypatch.setattr(runs, "remove_superseded", real)
    report = await _sweep(monkeypatch, sessions)
    assert _swept(report) == [first["run"]]
    assert await _run_ids(sessions) == {newest["run"]}


# ── An unranked run's answers ─────────────────────────────────────────────


async def _unranked(
    sessions: async_sessionmaker[AsyncSession], make: Callable[..., Any], movie_id: int
) -> dict[str, Any]:
    async with sessions() as session:
        return await make(session, movie_id)


async def test_a_select_deploys_the_poster_as_unranked_and_teaches_it(
    sessions: async_sessionmaker[AsyncSession],
    movie_folder: Path,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    unranked_run: Callable[..., Any],
) -> None:
    (movie_folder / "poster.jpg").write_bytes(ORIGINALS["r1.jpg"])
    older = await _run(sessions)
    ids = await _unranked(sessions, unranked_run, older["movie"])
    monkeypatch.setitem(ORIGINALS, "one-b.jpg", _jpeg((90, 90, 0)))

    result = await _answer(
        sessions, ids["run"], "k", action="select", candidate_id=ids["one-b.jpg"]
    )

    assert result.deploy_job is not None and result.rebuild_job is not None
    assert await _run_ids(sessions) == {ids["run"]}  # the answered run is the movie's only one
    again = await _answer(sessions, ids["run"], "k", action="select", candidate_id=ids["one-b.jpg"])
    assert not again.created and again.rebuild_job is not None
    assert await _count(sessions, Job) == 3  # the run's own, the write, and the rebuild
    await _drain_writes(database_url)
    assert (movie_folder / "poster.jpg").read_bytes() == ORIGINALS["one-b.jpg"]
    async with sessions() as session:
        (deployment,) = list(await session.scalars(select(Deployment)))
    assert (deployment.run_type, deployment.run_id) == ("unranked", ids["run"])
    assert deployment.initiated_by == "owner" and deployment.backup_file is not None
    async with sessions() as session:
        (liked,) = list(await session.scalars(select(Exemplar)))
    assert (liked.polarity, liked.state, liked.source_file) == ("positive", "active", "one-b.jpg")

    # The record of how it was chosen outlives the run.
    ranked = await _add_run(sessions, older["movie"])
    await _answer(sessions, ranked["run"], "k2", deploy=False)
    assert await _run_ids(sessions) == {ranked["run"]}
    async with sessions() as session:
        kept = await session.get(Deployment, deployment.id)
        assert kept is not None and (kept.run_id, kept.run_type) == (None, "unranked")


async def test_a_ranked_choice_is_recorded_as_ranked(
    sessions: async_sessionmaker[AsyncSession], movie_folder: Path, database_url: str
) -> None:
    ids = await _run(sessions)
    await _choose(sessions, ids, "r2", "k")
    await _drain_writes(database_url)
    async with sessions() as session:
        assert await session.scalar(select(Deployment.run_type)) == "ranked"


async def test_undoing_a_select_cancels_its_write_and_takes_the_poster_back(
    sessions: async_sessionmaker[AsyncSession],
    movie_folder: Path,
    database_url: str,
    unranked_run: Callable[..., Any],
) -> None:
    (movie_folder / "poster.jpg").write_bytes(ORIGINALS["r1.jpg"])
    movie_id = (await _run(sessions))["movie"]
    ids = await _unranked(sessions, unranked_run, movie_id)
    chosen = await _answer(
        sessions, ids["run"], "k", action="select", candidate_id=ids["one-a.jpg"]
    )
    assert chosen.deploy_job is not None
    async with sessions() as session:
        undone = await review.revoke(session, event_id=chosen.outcome.event.id)
    assert undone.rebuild_job is not None
    assert (await _job(sessions, chosen.deploy_job.id)).state == "cancelled"
    await _drain_writes(database_url)
    assert (movie_folder / "poster.jpg").read_bytes() == ORIGINALS["r1.jpg"]
    assert await _count(sessions, Deployment) == 0
    async with sessions() as session:
        assert await feedback.active_positive_count(session) == 0


async def test_a_dismiss_queues_nothing_and_removes_the_older_runs(
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    unranked_run: Callable[..., Any],
) -> None:
    older = await _run(sessions)
    ids = await _unranked(sessions, unranked_run, older["movie"])
    jobs = await _count(sessions, Job)
    result = await _answer(sessions, ids["run"], "k", action="dismiss")
    assert (result.deploy_job, result.rebuild_job) == (None, None)
    assert await _count(sessions, Job) == jobs
    assert await _run_ids(sessions) == {ids["run"]}
    assert _swept(await _sweep(monkeypatch, sessions)) == []


async def test_a_select_for_a_folder_that_cannot_be_written_is_refused(
    sessions: async_sessionmaker[AsyncSession],
    movie_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    unranked_run: Callable[..., Any],
) -> None:
    movie_id = (await _run(sessions))["movie"]
    ids = await _unranked(sessions, unranked_run, movie_id)
    movie_folder.chmod(0o555)
    try:
        with pytest.raises(feedback.FeedbackRefusedError, match="no permission to write"):
            await _answer(sessions, ids["run"], "k", action="select", candidate_id=ids["one-a.jpg"])
    finally:
        movie_folder.chmod(0o755)
    assert await _count(sessions, PreferenceEvent) == 0
