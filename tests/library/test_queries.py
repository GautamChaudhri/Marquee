from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.models import Movie
from marquee.library import queries


@pytest.mark.parametrize(
    ("text", "escaped"),
    [("plain", "plain"), ("100%", "100\\%"), ("a_b", "a\\_b"), ("back\\slash", "back\\\\slash")],
)
def test_escape_like(text: str, escaped: str) -> None:
    assert queries.escape_like(text) == escaped


@pytest.mark.db
async def test_list_and_get_leave_out_retired_movies(db_session: AsyncSession) -> None:
    now = datetime(2026, 11, 24, tzinfo=UTC)
    present = Movie(
        radarr_id=1,
        title="Here",
        sort_title="here",
        radarr_path="/m/Here",
        has_file=True,
        last_seen_at=now,
    )
    retired = Movie(
        radarr_id=2,
        title="Gone",
        sort_title="gone",
        radarr_path="/m/Gone",
        has_file=True,
        last_seen_at=now,
        is_present=False,
        retired_at=now,
    )
    db_session.add_all([present, retired])
    await db_session.commit()

    page = await queries.list_movies(db_session, include_unavailable=True)
    assert page.total == 1
    assert [row.movie.title for row in page.items] == ["Here"]
    assert (await queries.get_movie(db_session, present.id)).poster is None
    assert await queries.get_movie(db_session, retired.id) is None


@pytest.mark.db
async def test_a_masked_run_is_not_a_movies_latest_run(db_session: AsyncSession) -> None:
    from marquee.db.models import PosterRun

    now = datetime(2026, 11, 24, tzinfo=UTC)
    movie = Movie(
        radarr_id=1,
        title="Heat",
        sort_title="heat",
        radarr_path="/m/Heat",
        has_file=True,
        last_seen_at=now,
    )
    only_masked = Movie(
        radarr_id=2,
        title="Ran",
        sort_title="ran",
        radarr_path="/m/Ran",
        has_file=True,
        last_seen_at=now,
    )
    db_session.add_all([movie, only_masked])
    await db_session.flush()
    normal = PosterRun(movie_id=movie.id, state="completed", run_folder="a", started_at=now)
    masked = PosterRun(
        movie_id=movie.id, state="completed", run_folder="b", started_at=now, masked=True
    )
    alone = PosterRun(
        movie_id=only_masked.id, state="completed", run_folder="c", started_at=now, masked=True
    )
    db_session.add_all([normal, masked, alone])
    await db_session.commit()
    assert masked.id > normal.id

    found = await queries.get_movie(db_session, movie.id)
    assert found is not None and found.latest_run_id == normal.id
    page = await queries.list_movies(db_session)
    assert {row.movie.title: row.latest_run_id for row in page.items} == {
        "Heat": normal.id,
        "Ran": None,
    }
    with_run = await queries.list_movies(db_session, has_run=True)
    assert [row.movie.title for row in with_run.items] == ["Heat"]
    without = await queries.list_movies(db_session, has_run=False)
    assert [row.movie.title for row in without.items] == ["Ran"]


# ── Awaiting review ───────────────────────────────────────────────────────


async def _waiting_movie(session: AsyncSession, n: int, state: str) -> int:
    """A movie in one review state: none, waiting, answered, revoked, being_run, masked,
    or failed. ``being_run`` is a waiting movie the caller names as being run."""
    from marquee.db.models import PosterRun, PreferenceEvent

    now = datetime(2026, 11, 24, tzinfo=UTC)
    movie = Movie(
        radarr_id=n,
        title=f"Movie {n}",
        sort_title=f"movie {n:03d}",
        radarr_path=f"/m/Movie {n}",
        has_file=True,
        last_seen_at=now,
    )
    session.add(movie)
    await session.flush()
    if state == "none":
        return movie.id
    run = PosterRun(
        movie_id=movie.id,
        state="failed" if state == "failed" else "completed",
        run_folder=f"run-{n}",
        started_at=now,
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
            await session.flush()
    return movie.id


REVIEW_STATES = {
    "none": False,
    "waiting": True,
    "answered": False,
    "revoked": True,
    "being_run": False,
    "masked": False,
    "failed": False,
}


@pytest.mark.db
async def test_awaiting_review_is_the_review_list(db_session: AsyncSession) -> None:
    from marquee.taste import agreement

    ids = {
        state: await _waiting_movie(db_session, n, state)
        for n, state in enumerate(REVIEW_STATES, start=1)
    }
    await db_session.commit()
    being_run = {ids["being_run"]}

    page = await queries.list_movies(db_session, being_run=being_run)
    found = {row.movie.id: row.awaiting_review for row in page.items}
    assert found == {ids[state]: waiting for state, waiting in REVIEW_STATES.items()}
    pending = await agreement.pending_reviews(db_session, leave_out=being_run)
    assert {row.movie.id for row in page.items if row.awaiting_review} == {
        p.movie_id for p in pending
    }
    for state, waiting in REVIEW_STATES.items():
        row = await queries.get_movie(db_session, ids[state], being_run=being_run)
        assert row is not None and row.awaiting_review is waiting, state
    # Without the movies being run named, a waiting movie being run again is waiting.
    alone = await queries.get_movie(db_session, ids["being_run"])
    assert alone is not None and alone.awaiting_review


@pytest.mark.db
async def test_the_list_takes_the_same_queries_however_long_the_page(db_engine) -> None:
    from sqlalchemy import event

    from marquee.db.engine import create_session_factory

    sessions = create_session_factory(db_engine)

    async def statements_for(page_size: int) -> int:
        seen: list[str] = []

        def count(conn: object, cursor: object, statement: str, *args: object) -> None:
            seen.append(statement)

        async with sessions() as session:
            event.listen(db_engine.sync_engine, "before_cursor_execute", count)
            try:
                page = await queries.list_movies(session, page_size=page_size, being_run={1})
            finally:
                event.remove(db_engine.sync_engine, "before_cursor_execute", count)
        assert len(page.items) == page_size
        return len(seen)

    async with sessions() as session:
        for n, state in enumerate(list(REVIEW_STATES) * 3, start=1):
            await _waiting_movie(session, n, state)
        await session.commit()
    assert await statements_for(2) == await statements_for(20) == 2
