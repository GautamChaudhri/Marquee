"""Read queries over the movie library, for the API and later the jobs.

Retired movies (ones Radarr no longer lists) are never returned. The movie list shows only
movies with a file unless asked to include the ones Radarr still wants.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Select, Subquery, and_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.elements import ColumnElement

from marquee.db.models import (
    ARTWORK_POSTER,
    Artwork,
    Deployment,
    Movie,
    MovieTextSettings,
    PosterRun,
    PreferenceEvent,
)
from marquee.db.models.deployment import ACTION_DEPLOY
from marquee.db.models.run import RUN_COMPLETED, RUN_UNRANKED, in_product_loop
from marquee.db.models.taste import ACTION_REVOKE

MovieSort = Literal["title", "year", "added"]
SortOrder = Literal["asc", "desc"]
PosterOrigin = Literal["library", "marquee"]


@dataclass(frozen=True)
class MovieWithPoster:
    movie: Movie
    poster: Artwork | None
    latest_run_id: int | None = None
    awaiting_review: bool = False
    """The movie is in the Review list (:func:`awaiting_review`, less the movies being run)."""
    own_text: bool = False
    """The movie has text settings of its own: an override profile or additional text."""
    poster_unranked: bool = False
    """The poster in the folder was chosen in an unranked run (:func:`_poster_unranked`)."""


@dataclass(frozen=True)
class MoviePage:
    total: int
    items: list[MovieWithPoster]


def escape_like(text: str) -> str:
    """``text`` as a literal inside a LIKE pattern (escape character ``\\``)."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _poster_join() -> ColumnElement[bool]:
    return and_(Artwork.movie_id == Movie.id, Artwork.artwork_kind == ARTWORK_POSTER)


def _has_poster(origin: PosterOrigin | None = None) -> ColumnElement[bool]:
    # Its own alias, so the list query's join on artwork cannot correlate it away.
    poster = aliased(Artwork)
    conditions = [poster.movie_id == Movie.id, poster.artwork_kind == ARTWORK_POSTER]
    if origin is not None:
        conditions.append(poster.origin == origin)
    return exists(select(poster.id).where(*conditions))


def _has_run() -> ColumnElement[bool]:
    """A run of the product loop: a masked run does not count."""
    return exists(select(PosterRun.id).where(PosterRun.movie_id == Movie.id, in_product_loop()))


# ── What waits for a review ───────────────────────────────────────────────
# One definition for the Review list (``taste.agreement.pending_reviews``), the Library
# page's dot, and the ``needs-poster`` batch scope. Every table is aliased, so a query that
# selects the same tables cannot correlate these conditions away.


def latest_completed_runs() -> Subquery:
    """Each movie's newest completed run of the product loop: ``movie_id``, ``run_id``."""
    run = aliased(PosterRun)
    return (
        select(run.movie_id, func.max(run.id).label("run_id"))
        .where(run.state == RUN_COMPLETED, run.masked.is_(False))
        .group_by(run.movie_id)
        .subquery()
    )


def has_standing_feedback(run_id: ColumnElement[int]) -> ColumnElement[bool]:
    """The run has feedback that is not a revoke and is not revoked."""
    event = aliased(PreferenceEvent)
    revoker = aliased(PreferenceEvent)
    revoked = select(revoker.revokes_event_id).where(revoker.revokes_event_id.is_not(None))
    return exists(
        select(event.id).where(
            event.run_id == run_id,
            event.action != ACTION_REVOKE,
            event.id.not_in(revoked),
        )
    )


def awaiting_review(leave_out: Collection[int] = ()) -> ColumnElement[bool]:
    """The movie's newest completed run of the product loop has no standing feedback.

    ``leave_out`` names movies that never count: the Review list leaves out a movie that is
    being run again until its new run finishes.
    """
    latest = latest_completed_runs()
    condition = Movie.id.in_(
        select(latest.c.movie_id).where(~has_standing_feedback(latest.c.run_id))
    )
    if leave_out:
        condition = and_(condition, Movie.id.not_in(list(leave_out)))
    return condition


async def count_awaiting_review(session: AsyncSession, leave_out: Collection[int] = ()) -> int:
    """How many runs the Review list holds, one a movie."""
    count = await session.scalar(
        select(func.count())
        .select_from(Movie)
        .where(Movie.is_present.is_(True), awaiting_review(leave_out))
    )
    return int(count or 0)


def _order(sort: MovieSort, order: SortOrder | None = None) -> tuple[ColumnElement, ...]:
    if sort == "year":
        primary = (
            Movie.year.asc().nulls_last() if order == "asc" else Movie.year.desc().nulls_last()
        )
        return (primary, Movie.sort_title, Movie.id)
    if sort == "added":
        primary = (
            Movie.radarr_added_at.asc().nulls_last()
            if order == "asc"
            else Movie.radarr_added_at.desc().nulls_last()
        )
        return (primary, Movie.sort_title, Movie.id)
    if order == "desc":
        return (Movie.sort_title.desc(), Movie.id.desc())
    return (Movie.sort_title, Movie.id)


def _own_text() -> ColumnElement[bool]:
    """The movie has text settings of its own (``movie_text_settings`` keeps only those)."""
    return exists(select(MovieTextSettings.movie_id).where(MovieTextSettings.movie_id == Movie.id))


def _poster_unranked() -> ColumnElement[bool]:
    """The one definition of "the poster in the folder is unranked": the movie's newest deploy
    that wrote the bytes its poster row (joined as ``Artwork``) describes came from an unranked
    run. A restore or a recovery has no run of its own, so the poster it puts back is what it
    was when it was deployed."""
    newest = (
        select(Deployment.run_type)
        .where(
            Deployment.movie_id == Movie.id,
            Deployment.action == ACTION_DEPLOY,
            Deployment.new_sha256 == Artwork.sha256,
        )
        .order_by(Deployment.id.desc())
        .limit(1)
        .correlate(Movie, Artwork)
        .scalar_subquery()
    )
    return func.coalesce(newest == RUN_UNRANKED, False)


def _with_poster(
    being_run: Collection[int] = (),
) -> Select[tuple[Movie, Artwork, int | None, bool, bool, bool]]:
    latest_run = (
        select(func.max(PosterRun.id))
        .where(PosterRun.movie_id == Movie.id, in_product_loop())
        .scalar_subquery()
    )
    return select(
        Movie,
        Artwork,
        latest_run.label("latest_run_id"),
        awaiting_review(being_run).label("awaiting_review"),
        _own_text().label("own_text"),
        _poster_unranked().label("poster_unranked"),
    ).outerjoin(Artwork, _poster_join())


async def list_movies(
    session: AsyncSession,
    *,
    page: int = 1,
    page_size: int = 50,
    q: str | None = None,
    has_poster: bool | None = None,
    origin: PosterOrigin | None = None,
    has_run: bool | None = None,
    needs_review: bool | None = None,
    own_text: bool | None = None,
    include_unavailable: bool = False,
    sort: MovieSort = "title",
    order: SortOrder | None = None,
    being_run: Collection[int] = (),
) -> MoviePage:
    """One page of movies, with the total that match. ``origin`` keeps movies whose poster
    has that origin; ``has_run`` those with (or without) any run record; ``needs_review``
    those with (or without) a run awaiting review. ``being_run`` names the movies with a run
    queued or running, which are not awaiting review."""
    conditions: list[ColumnElement[bool]] = [Movie.is_present.is_(True)]
    if not include_unavailable:
        conditions.append(Movie.has_file.is_(True))
    if q:
        conditions.append(Movie.title.ilike(f"%{escape_like(q)}%", escape="\\"))
    if has_poster is not None:
        conditions.append(_has_poster() if has_poster else ~_has_poster())
    if origin is not None:
        conditions.append(_has_poster(origin))
    if has_run is not None:
        conditions.append(_has_run() if has_run else ~_has_run())
    if needs_review is not None:
        cond = awaiting_review(being_run)
        conditions.append(cond if needs_review else ~cond)
    if own_text is not None:
        conditions.append(_own_text() if own_text else ~_own_text())

    total = await session.scalar(select(func.count()).select_from(Movie).where(*conditions))
    rows = await session.execute(
        _with_poster(being_run)
        .where(*conditions)
        .order_by(*_order(sort, order))
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    return MoviePage(
        total=total or 0,
        items=[
            MovieWithPoster(movie, poster, latest, bool(waiting), bool(own), bool(unranked))
            for movie, poster, latest, waiting, own, unranked in rows
        ],
    )


async def get_movie(
    session: AsyncSession, movie_id: int, *, being_run: Collection[int] = ()
) -> MovieWithPoster | None:
    """One movie Radarr still lists, with or without a file."""
    row = (
        await session.execute(
            _with_poster(being_run).where(Movie.id == movie_id, Movie.is_present.is_(True))
        )
    ).first()
    if row is None:
        return None
    return MovieWithPoster(row[0], row[1], row[2], bool(row[3]), bool(row[4]), bool(row[5]))


async def posters_of(session: AsyncSession, movie_ids: Collection[int]) -> dict[int, Artwork]:
    """Each movie's poster row, by movie id, in one query; movies with none are left out."""
    if not movie_ids:
        return {}
    rows = await session.scalars(
        select(Artwork).where(
            Artwork.movie_id.in_(set(movie_ids)), Artwork.artwork_kind == ARTWORK_POSTER
        )
    )
    return {row.movie_id: row for row in rows}


async def movie_names(
    session: AsyncSession, movie_ids: Collection[int]
) -> dict[int, tuple[str, int | None]]:
    """Each movie's title and year, by movie id, in one query."""
    if not movie_ids:
        return {}
    rows = await session.execute(
        select(Movie.id, Movie.title, Movie.year).where(Movie.id.in_(set(movie_ids)))
    )
    return {row.id: (row.title, row.year) for row in rows}
