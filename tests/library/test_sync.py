"""The Radarr sync. The movie cases came from the old sync service's tests; the poster, path
check, lock, and dry-run cases are new with the artwork table."""

from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
from sqlalchemy import null, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from marquee.cancellation import JobCancelledError
from marquee.db.engine import create_session_factory
from marquee.db.models import Artwork, Movie
from marquee.fs.paths import SOURCE_ENVIRONMENT, SOURCE_SETTINGS, PathMapper, RootMapping
from marquee.integrations.arr.exceptions import ArrConnectionError
from marquee.integrations.tmdb.client import MovieDetails
from marquee.integrations.tmdb.exceptions import TMDBConnectionError, TMDBNotFoundError
from marquee.library import sync
from marquee.library.sync import (
    MovieDataError,
    PosterAction,
    PosterStat,
    SyncAlreadyRunningError,
    SyncPathError,
    SyncUnavailableError,
    apply_radarr_movie,
    check_root_folders,
    parse_radarr_movie,
    poster_action,
    stat_poster,
)

RADARR_ROOT = "/radarr/movies"


def _radarr_movie(**overrides: Any) -> dict[str, Any]:
    """A minimal entry of Radarr's movie list."""
    movie: dict[str, Any] = {
        "id": 1,
        "title": "Dune",
        "sortTitle": "dune",
        "year": 2021,
        "tmdbId": 438631,
        "imdbId": "tt1160419",
        "genres": ["Science Fiction", "Adventure"],
        "path": f"{RADARR_ROOT}/4K/Dune (2021)",
        "rootFolderPath": f"{RADARR_ROOT}/4K",
        "hasFile": True,
        "added": "2024-05-01T10:20:30Z",
        "movieFile": {"id": 11, "relativePath": "Dune (2021).mkv", "size": 1234},
    }
    movie.update(overrides)
    return movie


class FakeRadarr:
    def __init__(self, movies: list[dict[str, Any]], roots: list[str] | None = None) -> None:
        self.movies = movies
        self.roots = roots if roots is not None else [f"{RADARR_ROOT}/1080p", f"{RADARR_ROOT}/4K"]

    async def get_root_folders(self) -> list[dict]:
        return [{"path": root} for root in self.roots]

    async def get_movies(self) -> list[dict]:
        return self.movies


TITLES = {
    "original_title": "Dune",
    "origin_country": ["US"],
    "alternative_titles": [
        {"iso_3166_1": "US", "title": "Dune: Part One", "type": ""},
        {"iso_3166_1": "CN", "title": "沙丘", "type": ""},
    ],
}


class FakeTMDB:
    def __init__(self, details: MovieDetails | Exception | None = None) -> None:
        self.details = details or MovieDetails(
            director="Denis Villeneuve",
            production_companies=["Legendary Pictures", "Warner Bros."],
            tagline="It begins.",
            titles=TITLES,
        )
        self.calls: list[int] = []

    async def get_movie_details(self, tmdb_id: int) -> MovieDetails:
        self.calls.append(tmdb_id)
        if isinstance(self.details, Exception):
            raise self.details
        return self.details


# ── Parsing Radarr's record (no database) ─────────────────────────────────


def test_parse_keeps_what_the_schema_holds() -> None:
    record = parse_radarr_movie(_radarr_movie())
    assert record.radarr_id == 1
    assert record.title == "Dune"
    assert record.sort_title == "dune"
    assert record.year == 2021
    assert record.tmdb_id == 438631
    assert record.genres == ["Science Fiction", "Adventure"]
    assert record.radarr_path == f"{RADARR_ROOT}/4K/Dune (2021)"
    assert (record.has_file, record.file_relative_path, record.file_size_bytes) == (
        True,
        "Dune (2021).mkv",
        1234,
    )
    assert record.radarr_file_id == 11
    assert record.radarr_added_at == datetime(2024, 5, 1, 10, 20, 30, tzinfo=UTC)


def test_parse_treats_radarr_zeroes_and_gaps_as_unknown() -> None:
    record = parse_radarr_movie(
        _radarr_movie(year=0, tmdbId=0, sortTitle="", genres=None, added="0001-01-01T00:00:00Z")
    )
    assert record.year is None
    assert record.tmdb_id is None
    assert record.sort_title == "dune"
    assert record.genres == []
    assert record.radarr_added_at is None


def test_a_movie_without_a_file_has_no_file_fields() -> None:
    record = parse_radarr_movie(_radarr_movie(hasFile=False))
    assert not record.has_file
    assert (record.file_relative_path, record.file_size_bytes, record.radarr_file_id) == (
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    "data",
    [
        None,
        {"title": "No id", "path": "/radarr/movies/x"},
        _radarr_movie(id=0),
        _radarr_movie(id=2**31),
        _radarr_movie(title=None),
        _radarr_movie(title="   "),
        _radarr_movie(path=None),
        _radarr_movie(path="relative/Dune"),
        _radarr_movie(path="/radarr/movies/\0"),
    ],
)
def test_parse_refuses_an_unusable_movie(data: Any) -> None:
    with pytest.raises(MovieDataError):
        parse_radarr_movie(data)


def test_apply_reports_whether_anything_changed() -> None:
    now = datetime(2026, 11, 24, tzinfo=UTC)
    movie = Movie(radarr_id=1, is_present=True)
    record = parse_radarr_movie(_radarr_movie())
    assert apply_radarr_movie(movie, record, now) is True
    assert apply_radarr_movie(movie, record, now) is False
    assert apply_radarr_movie(movie, parse_radarr_movie(_radarr_movie(title="Dune 2")), now)


def test_a_changed_tmdb_id_clears_the_tmdb_details() -> None:
    now = datetime(2026, 11, 24, tzinfo=UTC)
    movie = Movie(radarr_id=1, is_present=True, director="Someone", tmdb_enriched_at=now)
    apply_radarr_movie(movie, parse_radarr_movie(_radarr_movie()), now)
    assert (movie.director, movie.production_companies, movie.tagline) == (None, None, None)
    assert movie.tmdb_enriched_at is None


# ── Poster decisions (no database) ────────────────────────────────────────

_STAT = PosterStat(size_bytes=10, modified_at=datetime(2026, 1, 2, 3, 4, 5, 6, tzinfo=UTC))


def _row(**values: Any) -> Artwork:
    defaults: dict[str, Any] = {
        "origin": "library",
        "file_name": "poster.jpg",
        "size_bytes": _STAT.size_bytes,
        "file_modified_at": _STAT.modified_at,
    }
    return Artwork(**{**defaults, **values})


@pytest.mark.parametrize(
    ("row", "poster", "action"),
    [
        (None, None, PosterAction.LEAVE),
        (None, _STAT, PosterAction.HASH),
        (_row(), _STAT, PosterAction.KEEP),
        (_row(size_bytes=11), _STAT, PosterAction.HASH),
        (_row(file_modified_at=datetime(2098, 1, 1, tzinfo=UTC)), _STAT, PosterAction.HASH),
        (_row(), None, PosterAction.DELETE),
        # A poster Marquee wrote is kept, hashed again, or deleted the same way.
        (_row(origin="marquee"), _STAT, PosterAction.KEEP),
        (_row(origin="marquee", size_bytes=11), _STAT, PosterAction.HASH),
        (_row(origin="marquee"), None, PosterAction.DELETE),
        # An origin the sync does not know is never changed, whatever is on disk.
        (_row(origin="deployed"), None, PosterAction.LEAVE),
        (_row(origin="deployed", size_bytes=99), _STAT, PosterAction.LEAVE),
        # A row naming another file than the poster's name now is hashed under the new name.
        (_row(file_name="Dune (2021).jpg"), _STAT, PosterAction.HASH),
        (_row(file_name="Dune (2021).jpg"), None, PosterAction.DELETE),
    ],
)
def test_poster_action(row: Artwork | None, poster: PosterStat | None, action: str) -> None:
    assert poster_action(row, poster, "poster.jpg") is action


def test_modification_times_compare_by_equality_even_in_the_future(tmp_path: Path) -> None:
    poster = tmp_path / "poster.jpg"
    poster.write_bytes(b"x")
    future_ns = 4_070_908_800_123_456_789  # 2099, with sub-microsecond digits
    os.utime(poster, ns=(future_ns, future_ns))
    first = stat_poster(poster)
    assert first is not None
    assert first.modified_at == datetime(2099, 1, 1, 0, 0, 0, 123456, tzinfo=UTC)
    row = _row(size_bytes=1, file_modified_at=first.modified_at)
    assert poster_action(row, first, "poster.jpg") is PosterAction.KEEP


def test_stat_poster_ignores_symbolic_links_and_missing_files(tmp_path: Path) -> None:
    target = tmp_path / "real.jpg"
    target.write_bytes(b"x")
    link = tmp_path / "poster.jpg"
    link.symlink_to(target)
    assert stat_poster(link) is None
    assert stat_poster(tmp_path / "absent.jpg") is None


# ── The path check (no database) ──────────────────────────────────────────


def _mapper(local_root: Path, source: str = SOURCE_SETTINGS) -> PathMapper:
    return PathMapper([RootMapping(PurePosixPath(RADARR_ROOT), local_root)], source=source)


def _library(root: Path) -> Path:
    """Two quality folders, as Radarr's two root folders see them."""
    (root / "1080p").mkdir(parents=True)
    (root / "4K").mkdir()
    return root


def test_the_path_check_passes_when_every_root_folder_exists(tmp_path: Path) -> None:
    root = _library(tmp_path / "movies")
    folders = [{"path": f"{RADARR_ROOT}/1080p"}, {"path": f"{RADARR_ROOT}/4K"}]
    assert check_root_folders(folders, _mapper(root)) == 2


def test_the_path_check_names_a_missing_folder_and_where_to_fix_it(tmp_path: Path) -> None:
    root = tmp_path / "movies"
    (root / "4K").mkdir(parents=True)
    # Folders saved on the Settings page: the message points at the page.
    with pytest.raises(SyncPathError, match=r"1080p not found.*library folders in Settings"):
        check_root_folders([{"path": f"{RADARR_ROOT}/1080p"}], _mapper(root))
    # Folders the environment sets: the message names its variables.
    with pytest.raises(SyncPathError, match=r"1080p.*MOVIE_ROOTS and RADARR_MOVIE_ROOTS"):
        check_root_folders([{"path": f"{RADARR_ROOT}/1080p"}], _mapper(root, SOURCE_ENVIRONMENT))


def test_the_path_check_names_an_unmapped_folder(tmp_path: Path) -> None:
    root = _library(tmp_path / "m")
    with pytest.raises(SyncPathError, match=r"/elsewhere/movies.*Settings, Connections"):
        check_root_folders([{"path": "/elsewhere/movies"}], _mapper(root))
    with pytest.raises(SyncPathError, match=r"/elsewhere/movies.*RADARR_MOVIE_ROOTS"):
        check_root_folders([{"path": "/elsewhere/movies"}], _mapper(root, SOURCE_ENVIRONMENT))


def test_the_path_check_needs_at_least_one_root_folder(tmp_path: Path) -> None:
    with pytest.raises(SyncPathError, match="no root folders"):
        check_root_folders([], _mapper(_library(tmp_path / "m")))


# ── The sync against the database ─────────────────────────────────────────


def _title_folder(root: Path, quality: str, name: str, *, poster: bytes | None = None) -> Path:
    folder = root / quality / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name} - [Bluray-1080p].mkv").write_bytes(b"")
    if poster is not None:
        (folder / "poster.jpg").write_bytes(poster)
    return folder


@pytest.fixture
def library(tmp_path: Path) -> Path:
    root = _library(tmp_path / "movies")
    _title_folder(root, "4K", "Dune (2021)", poster=b"\xff\xd8dune poster")
    return root


@pytest.fixture
def factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


Run = Callable[..., Any]


@pytest.fixture
def run(factory: async_sessionmaker[AsyncSession], library: Path) -> Run:
    async def _run(radarr: FakeRadarr, **kwargs: Any) -> sync.SyncReport:
        return await sync.sync_library(
            session_factory=factory,
            radarr=radarr,
            mapper=_mapper(library),
            movie_roots=[library],
            **kwargs,
        )

    return _run


async def _movies(factory: async_sessionmaker[AsyncSession]) -> list[Movie]:
    async with factory() as session:
        return list((await session.scalars(select(Movie).order_by(Movie.radarr_id))).all())


async def _artwork(factory: async_sessionmaker[AsyncSession]) -> list[Artwork]:
    async with factory() as session:
        return list((await session.scalars(select(Artwork))).all())


@pytest.mark.db
async def test_a_new_movie_is_created(run: Run, factory: async_sessionmaker) -> None:
    report = await run(FakeRadarr([_radarr_movie()]))
    assert (report.created, report.updated, report.unchanged, report.failed) == (1, 0, 0, 0)
    (movie,) = await _movies(factory)
    assert movie.title == "Dune"
    assert movie.tmdb_id == 438631
    assert movie.radarr_path == f"{RADARR_ROOT}/4K/Dune (2021)"
    assert movie.has_file is True
    assert movie.is_present is True


@pytest.mark.db
async def test_an_existing_movie_is_updated_not_duplicated(
    run: Run, factory: async_sessionmaker
) -> None:
    await run(FakeRadarr([_radarr_movie(title="Old Title", year=2000)]))
    report = await run(FakeRadarr([_radarr_movie()]))
    assert (report.created, report.updated) == (0, 1)
    (movie,) = await _movies(factory)
    assert (movie.title, movie.year) == ("Dune", 2021)


@pytest.mark.db
async def test_a_second_sync_creates_nothing_and_hashes_nothing(
    run: Run, factory: async_sessionmaker
) -> None:
    first = await run(FakeRadarr([_radarr_movie()]))
    (before,) = await _movies(factory)
    second = await run(FakeRadarr([_radarr_movie()]))
    (after,) = await _movies(factory)
    assert (first.posters_found, first.posters_hashed) == (1, 1)
    assert (second.created, second.updated, second.unchanged) == (0, 0, 1)
    assert (second.posters_found, second.posters_hashed, second.posters_removed) == (1, 0, 0)
    assert after.last_seen_at > before.last_seen_at
    assert after.updated_at == before.updated_at


@pytest.mark.db
async def test_a_movie_radarr_drops_is_retired_and_comes_back(
    run: Run, factory: async_sessionmaker
) -> None:
    await run(FakeRadarr([_radarr_movie(), _radarr_movie(id=99, title="Retire Me")]))
    report = await run(FakeRadarr([_radarr_movie()]))
    assert report.retired == 1
    retired = (await _movies(factory))[1]
    assert (retired.is_present, retired.retired_at is not None) == (False, True)

    report = await run(FakeRadarr([_radarr_movie(), _radarr_movie(id=99, title="Retire Me")]))
    assert report.updated == 1
    back = (await _movies(factory))[1]
    assert (back.is_present, back.retired_at) == (True, None)


@pytest.mark.db
async def test_a_partial_sync_never_retires(run: Run, factory: async_sessionmaker) -> None:
    await run(FakeRadarr([_radarr_movie(), _radarr_movie(id=99, title="Keep Me")]))
    report = await run(FakeRadarr([_radarr_movie(), {"id": 2, "title": None}]))
    assert (report.failed, report.retired, report.failed_radarr_ids) == (1, 0, [2])
    keep = (await _movies(factory))[1]
    assert (keep.is_present, keep.retired_at) == (True, None)


@pytest.mark.db
async def test_a_bad_movie_is_counted_and_the_others_go_on(
    run: Run, factory: async_sessionmaker
) -> None:
    report = await run(
        FakeRadarr(
            [
                _radarr_movie(),
                {"id": 2, "title": None},
                _radarr_movie(id=3, path=f"{RADARR_ROOT}/../etc"),
                _radarr_movie(id=1),
            ]
        )
    )
    assert report.created == 1
    assert report.failed == 3
    assert [m.radarr_id for m in await _movies(factory)] == [1]


@pytest.mark.db
async def test_tmdb_details_fill_in_once(run: Run, factory: async_sessionmaker) -> None:
    tmdb = FakeTMDB()
    report = await run(FakeRadarr([_radarr_movie()]), tmdb=tmdb)
    assert (report.tmdb_enriched, report.tmdb_failed) == (1, 0)
    (movie,) = await _movies(factory)
    assert movie.director == "Denis Villeneuve"
    assert movie.production_companies == ["Legendary Pictures", "Warner Bros."]
    assert movie.tagline == "It begins."
    # As TMDB gives them: what counts is decided when a run starts.
    assert movie.tmdb_titles == TITLES
    assert movie.tmdb_enriched_at is not None

    await run(FakeRadarr([_radarr_movie()]), tmdb=tmdb)
    assert tmdb.calls == [438631]


@pytest.mark.db
async def test_a_movie_enriched_before_its_titles_were_kept_gets_only_them(
    run: Run, factory: async_sessionmaker
) -> None:
    await _without_titles(run, factory)
    (before,) = await _movies(factory)
    assert before.tmdb_titles is None
    # TMDB's other details have changed since. They stay: nobody asked for new decisions.
    tmdb = FakeTMDB(MovieDetails(director="Another", tagline="New", titles=TITLES))
    report = await run(FakeRadarr([_radarr_movie()]), tmdb=tmdb)
    (movie,) = await _movies(factory)
    assert report.tmdb_enriched == 1 and movie.tmdb_titles == TITLES
    assert (movie.director, movie.tagline) == ("Denis Villeneuve", "It begins.")
    assert movie.tmdb_enriched_at == before.tmdb_enriched_at
    await run(FakeRadarr([_radarr_movie()]), tmdb=tmdb)
    assert tmdb.calls == [438631]


@pytest.mark.db
async def test_a_movie_tmdb_has_no_titles_for_is_asked_about_once(run: Run) -> None:
    tmdb = FakeTMDB(MovieDetails(director="Someone"))
    for _ in range(2):
        await run(FakeRadarr([_radarr_movie()]), tmdb=tmdb)
    assert tmdb.calls == [438631]


@pytest.mark.db
@pytest.mark.parametrize("refused", ["\x00", "\ud800", "\udfff"], ids=["null", "high", "low"])
async def test_text_the_database_refuses_does_not_fail_the_sync(
    run: Run, factory: async_sessionmaker, refused: str
) -> None:
    """One odd title at TMDB failed every sync: the whole library went unsynced."""
    odd = MovieDetails(
        director=f"Denis{refused} Villeneuve",
        production_companies=[refused, f"Legendary{refused}", "Legendary"],
        tagline=refused,
        titles={
            "original_title": f"Du{refused}ne",
            "origin_country": [f"US{refused}"],
            "alternative_titles": [
                {"iso_3166_1": f"G{refused}B", "title": f"Dune{refused} Two", "type": refused},
                {"iso_3166_1": "US", "title": f" {refused}", "type": ""},
                {"iso_3166_1": "CN", "title": "沙丘 🎬", "type": ""},
            ],
        },
    )

    class OneOdd(FakeTMDB):
        async def get_movie_details(self, tmdb_id: int) -> MovieDetails:
            plain = await super().get_movie_details(tmdb_id)
            return odd if tmdb_id == 1 else plain

    listed = [_radarr_movie(id=1, tmdbId=1), _radarr_movie(id=2, tmdbId=2)]
    report = await run(FakeRadarr(listed), tmdb=OneOdd())
    assert (report.created, report.tmdb_enriched, report.tmdb_failed, report.ok) == (2, 2, 0, True)
    cleaned, other = await _movies(factory)
    assert (cleaned.director, cleaned.tagline) == ("Denis Villeneuve", None)
    assert cleaned.production_companies == ["Legendary"]
    assert cleaned.tmdb_titles == {
        "original_title": "Dune",
        "origin_country": ["US"],
        "alternative_titles": [
            {"iso_3166_1": "GB", "title": "Dune Two", "type": ""},
            {"iso_3166_1": "CN", "title": "沙丘 🎬", "type": ""},
        ],
    }
    assert other.tmdb_titles == TITLES and other.director == "Denis Villeneuve"


async def _without_titles(run: Run, factory: async_sessionmaker) -> None:
    """A movie whose details were fetched before its titles were kept."""
    await run(FakeRadarr([_radarr_movie()]), tmdb=FakeTMDB())
    async with factory() as session, session.begin():
        await session.execute(update(Movie).values(tmdb_titles=null()))


@pytest.mark.db
async def test_a_movie_tmdb_no_longer_has_is_asked_for_its_titles_once(
    run: Run, factory: async_sessionmaker
) -> None:
    await _without_titles(run, factory)
    gone = FakeTMDB(TMDBNotFoundError("Not found on TMDB"))
    failed = [(await run(FakeRadarr([_radarr_movie()]), tmdb=gone)).tmdb_failed for _ in range(3)]
    assert gone.calls == [438631] and failed == [1, 0, 0]
    (movie,) = await _movies(factory)
    assert movie.tmdb_titles == {} and movie.director == "Denis Villeneuve"
    # Another TMDB id is another movie there, and is asked for.
    found = FakeTMDB()
    await run(FakeRadarr([_radarr_movie(tmdbId=99)]), tmdb=found)
    assert found.calls == [99]
    assert (await _movies(factory))[0].tmdb_titles == TITLES


@pytest.mark.db
async def test_any_other_failure_is_tried_again(run: Run, factory: async_sessionmaker) -> None:
    await _without_titles(run, factory)
    silent = FakeTMDB(TMDBConnectionError("TMDB request timed out"))
    for _ in range(2):
        await run(FakeRadarr([_radarr_movie()]), tmdb=silent)
    assert silent.calls == [438631, 438631]
    assert (await _movies(factory))[0].tmdb_titles is None


@pytest.mark.db
async def test_a_movie_never_enriched_is_asked_for_until_tmdb_has_it(
    run: Run, factory: async_sessionmaker
) -> None:
    gone = FakeTMDB(TMDBNotFoundError("Not found on TMDB"))
    for _ in range(2):
        await run(FakeRadarr([_radarr_movie()]), tmdb=gone)
    assert gone.calls == [438631, 438631]
    await run(FakeRadarr([_radarr_movie()]), tmdb=FakeTMDB())
    (movie,) = await _movies(factory)
    assert movie.director == "Denis Villeneuve" and movie.tmdb_titles == TITLES


@pytest.mark.db
async def test_tmdb_details_only_for_movies_with_a_file(run: Run) -> None:
    tmdb = FakeTMDB()
    await run(FakeRadarr([_radarr_movie(hasFile=False)]), tmdb=tmdb)
    assert tmdb.calls == []


@pytest.mark.db
async def test_a_changed_tmdb_id_fetches_the_details_again(
    run: Run, factory: async_sessionmaker
) -> None:
    await run(FakeRadarr([_radarr_movie(tmdbId=99)]), tmdb=FakeTMDB())
    tmdb = FakeTMDB(MovieDetails(director="Another", production_companies=["New"], tagline=None))
    await run(FakeRadarr([_radarr_movie(tmdbId=438631)]), tmdb=tmdb)
    (movie,) = await _movies(factory)
    assert movie.tmdb_id == 438631
    assert movie.tmdb_titles == {}
    assert (movie.director, movie.production_companies, movie.tagline) == (
        "Another",
        ["New"],
        None,
    )
    assert tmdb.calls == [438631]


@pytest.mark.db
async def test_a_tmdb_failure_does_not_fail_the_sync(run: Run, factory: async_sessionmaker) -> None:
    report = await run(FakeRadarr([_radarr_movie()]), tmdb=FakeTMDB(RuntimeError("boom")))
    assert (report.failed, report.tmdb_failed, report.ok) == (0, 1, True)
    (movie,) = await _movies(factory)
    assert (movie.director, movie.tmdb_enriched_at) == (None, None)


@pytest.mark.db
async def test_the_poster_is_hashed_and_recorded_by_file_name(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    await run(FakeRadarr([_radarr_movie()]))
    (row,) = await _artwork(factory)
    poster = library / "4K" / "Dune (2021)" / "poster.jpg"
    assert row.file_name == "poster.jpg"
    assert row.sha256 == hashlib.sha256(poster.read_bytes()).hexdigest()
    assert row.size_bytes == poster.stat().st_size
    assert (row.subject_kind, row.artwork_kind, row.origin) == ("movie", "poster", "library")


@pytest.mark.db
async def test_a_changed_poster_is_hashed_again(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    await run(FakeRadarr([_radarr_movie()]))
    poster = library / "4K" / "Dune (2021)" / "poster.jpg"
    poster.write_bytes(b"\xff\xd8a different poster")
    report = await run(FakeRadarr([_radarr_movie()]))
    assert report.posters_hashed == 1
    (row,) = await _artwork(factory)
    assert row.sha256 == hashlib.sha256(b"\xff\xd8a different poster").hexdigest()


async def _make_marquees(factory: async_sessionmaker[AsyncSession]) -> None:
    """Mark every poster row as one Marquee wrote, as a deploy leaves it."""
    async with factory() as session:
        await session.execute(update(Artwork).values(origin="marquee"))
        await session.commit()


@pytest.mark.db
async def test_a_poster_marquee_wrote_keeps_its_origin_while_its_bytes_hold(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    await run(FakeRadarr([_radarr_movie()]))
    await _make_marquees(factory)
    poster = library / "4K" / "Dune (2021)" / "poster.jpg"

    report = await run(FakeRadarr([_radarr_movie()]))
    assert (report.posters_hashed, report.posters_replaced_by_hand) == (0, 0)

    # Touched but the same bytes: the new time is recorded and the origin stays.
    os.utime(poster, ns=(1_800_000_000_000_000_000, 1_800_000_000_000_000_000))
    report = await run(FakeRadarr([_radarr_movie()]))
    assert (report.posters_hashed, report.posters_replaced_by_hand) == (1, 0)
    (row,) = await _artwork(factory)
    assert row.origin == "marquee"
    assert row.file_modified_at == stat_poster(poster).modified_at  # type: ignore[union-attr]


@pytest.mark.db
async def test_a_poster_marquee_wrote_then_replaced_by_hand_is_the_owners_again(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    await run(FakeRadarr([_radarr_movie()]))
    await _make_marquees(factory)
    poster = library / "4K" / "Dune (2021)" / "poster.jpg"
    poster.write_bytes(b"\xff\xd8the owner's own pick")

    report = await run(FakeRadarr([_radarr_movie()]))

    assert (report.posters_hashed, report.posters_replaced_by_hand) == (1, 1)
    (row,) = await _artwork(factory)
    assert row.origin == "library"
    assert row.sha256 == hashlib.sha256(b"\xff\xd8the owner's own pick").hexdigest()


@pytest.mark.db
async def test_a_poster_marquee_wrote_that_is_gone_loses_its_row(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    await run(FakeRadarr([_radarr_movie()]))
    await _make_marquees(factory)
    (library / "4K" / "Dune (2021)" / "poster.jpg").unlink()

    report = await run(FakeRadarr([_radarr_movie()]))

    assert report.posters_removed == 1
    assert await _artwork(factory) == []


@pytest.mark.db
async def test_a_poster_that_is_gone_loses_its_row(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    await run(FakeRadarr([_radarr_movie()]))
    (library / "4K" / "Dune (2021)" / "poster.jpg").unlink()
    report = await run(FakeRadarr([_radarr_movie()]))
    assert report.posters_removed == 1
    assert await _artwork(factory) == []


@pytest.mark.db
async def test_a_folder_the_scan_did_not_find_keeps_its_row(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    _title_folder(library, "4K", "Other (2000)")
    await run(FakeRadarr([_radarr_movie()]))
    (library / "4K" / "Dune (2021)").rename(library / "4K" / ".moved away")
    report = await run(FakeRadarr([_radarr_movie()]))
    assert report.posters_removed == 0
    assert report.movies_without_folder == ["Dune (2021)"]
    assert len(await _artwork(factory)) == 1


@pytest.mark.db
async def test_folders_and_movies_that_do_not_match_are_reported(run: Run, library: Path) -> None:
    _title_folder(library, "1080p", "Not In Radarr (1999)")
    report = await run(
        FakeRadarr(
            [
                _radarr_movie(),
                _radarr_movie(id=2, title="Gone", year=2001, path=f"{RADARR_ROOT}/4K/Gone (2001)"),
                _radarr_movie(id=3, title="Wanted", path=f"{RADARR_ROOT}/4K/W", hasFile=False),
            ]
        )
    )
    assert report.folders_without_movie == ["1080p/Not In Radarr (1999)"]
    assert report.movies_without_folder == ["Gone (2001)"]
    assert report.with_file == 2


@pytest.mark.db
async def test_movies_at_any_depth_in_a_root_folder_are_found(
    factory: async_sessionmaker, tmp_path: Path
) -> None:
    """The folder is wherever Radarr's path says, with no quality folder and no id in a name."""
    root = tmp_path / "flat"
    heat = root / "Heat (1995)"
    heat.mkdir(parents=True)
    (heat / "Heat.1995.1080p.mkv").write_bytes(b"")
    (heat / "poster.jpg").write_bytes(b"heat poster")
    alien = root / "Collections" / "Alien" / "Alien (1979)"
    alien.mkdir(parents=True)
    (alien / "poster.jpg").write_bytes(b"alien poster")
    (root / "Stray").mkdir()
    (root / ".marquee").mkdir()
    deep = f"{RADARR_ROOT}/Collections"
    radarr = FakeRadarr(
        [
            _radarr_movie(id=1, title="Heat", year=1995, path=f"{RADARR_ROOT}/Heat (1995)"),
            _radarr_movie(id=2, title="Alien", year=1979, path=f"{deep}/Alien/Alien (1979)"),
            _radarr_movie(id=3, title="Gone", year=2001, path=f"{deep}/Gone (2001)"),
        ],
        roots=[RADARR_ROOT],
    )
    report = await sync.sync_library(
        session_factory=factory, radarr=radarr, mapper=_mapper(root), movie_roots=[root]
    )
    assert (report.posters_found, report.posters_hashed) == (2, 2)
    assert report.movies_without_folder == ["Gone (2001)"]
    assert report.folders_without_movie == ["flat/Stray"]
    names = {row.movie_id: row.sha256 for row in await _artwork(factory)}
    assert sorted(names.values()) == sorted(
        hashlib.sha256(data).hexdigest() for data in (b"heat poster", b"alien poster")
    )


@pytest.mark.db
async def test_a_root_folder_showing_nothing_stops_the_sync_before_any_write(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    """Only hidden entries in a root folder Radarr has a movie with a file in: not mounted."""
    for entry in (library / "4K" / "Dune (2021)").iterdir():
        entry.unlink()
    (library / "4K" / "Dune (2021)").rmdir()
    (library / "4K" / ".marquee").mkdir()
    with pytest.raises(SyncPathError, match=r"4K is empty.*Check that the share is mounted"):
        await run(FakeRadarr([_radarr_movie()]))
    assert await _movies(factory) == []
    # A movie Radarr only wants (no file) may well have no folder yet.
    report = await run(FakeRadarr([_radarr_movie(hasFile=False)]))
    assert report.movies_without_folder == [] and report.created == 1


@pytest.mark.db
@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
async def test_a_folder_that_cannot_be_read_keeps_its_row(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    await run(FakeRadarr([_radarr_movie()]))
    folder = library / "4K" / "Dune (2021)"
    folder.chmod(0)
    try:
        report = await run(FakeRadarr([_radarr_movie()]))
    finally:
        folder.chmod(0o755)
    assert (report.posters_unreadable, report.posters_removed) == (1, 0)
    assert report.movies_without_folder == []
    assert len(await _artwork(factory)) == 1


@pytest.mark.db
async def test_a_folder_gone_after_the_listing_keeps_its_row(
    run: Run,
    factory: async_sessionmaker,
    library: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The root folder's listing still shows the folder, but by the time its poster is looked
    for it has gone (moved, or a share answering "not found"): its row stays."""
    await run(FakeRadarr([_radarr_movie()]))
    folder = library / "4K" / "Dune (2021)"
    real_stat = sync.stat_poster

    def moved_away_first(path: Path) -> PosterStat | None:
        if folder.exists():
            folder.rename(tmp_path / "moved")
        return real_stat(path)

    monkeypatch.setattr(sync, "stat_poster", moved_away_first)
    report = await run(FakeRadarr([_radarr_movie()]))

    assert report.posters_removed == 0
    assert report.movies_without_folder == ["Dune (2021)"]
    assert len(await _artwork(factory)) == 1


def test_a_root_folder_that_cannot_be_listed_is_a_path_error(tmp_path: Path) -> None:
    with pytest.raises(SyncPathError, match="unreadable .*Check that the share is mounted"):
        sync.list_root_folders([tmp_path / "absent"])


@pytest.mark.db
async def test_a_missing_root_folder_stops_the_sync_before_any_write(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    (library / "1080p").rmdir()
    with pytest.raises(SyncPathError, match="1080p"):
        await run(FakeRadarr([_radarr_movie()]))
    assert await _movies(factory) == []


async def test_a_share_that_does_not_answer_in_time_is_not_a_missing_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A slow share may answer on the next attempt; a folder that is not there will not."""
    root = _library(tmp_path / "movies")
    release = threading.Event()

    def hangs(root_folders: Any, mapper: PathMapper) -> int:
        release.wait(5)
        return 2

    monkeypatch.setattr(sync, "check_root_folders", hangs)
    monkeypatch.setattr(sync, "ROOT_FOLDER_TIMEOUT_S", 0.05)
    try:
        with pytest.raises(SyncUnavailableError, match="did not answer within") as raised:
            await sync.sync_library(
                session_factory=None,  # type: ignore[arg-type]
                radarr=FakeRadarr([]),
                mapper=_mapper(root),
                movie_roots=[root],
            )
    finally:
        release.set()
    assert not isinstance(raised.value, SyncPathError)


@pytest.mark.parametrize("request_name", ["get_root_folders", "get_movies"])
async def test_radarr_not_answering_is_unavailable(request_name: str, tmp_path: Path) -> None:
    root = _library(tmp_path / "movies")
    radarr = FakeRadarr([])

    async def times_out() -> list[dict]:
        raise ArrConnectionError("Radarr request timed out")

    setattr(radarr, request_name, times_out)
    with pytest.raises(SyncUnavailableError, match="^Radarr request timed out$"):
        await sync.sync_library(
            session_factory=None,  # type: ignore[arg-type]
            radarr=radarr,
            mapper=_mapper(root),
            movie_roots=[root],
        )


@pytest.mark.db
async def test_an_absent_library_cannot_look_like_deleted_posters(
    factory: async_sessionmaker, run: Run, library: Path, tmp_path: Path
) -> None:
    await run(FakeRadarr([_radarr_movie()]))
    absent = tmp_path / "unmounted"
    with pytest.raises(SyncPathError):
        await sync.sync_library(
            session_factory=factory,
            radarr=FakeRadarr([_radarr_movie()]),
            mapper=_mapper(absent),
            movie_roots=[absent],
        )
    assert len(await _artwork(factory)) == 1


@pytest.mark.db
async def test_a_dry_run_writes_nothing(run: Run, factory: async_sessionmaker) -> None:
    report = await run(FakeRadarr([_radarr_movie()]), dry_run=True)
    assert (report.dry_run, report.created, report.posters_hashed) == (True, 1, 1)
    assert await _movies(factory) == []
    assert await _artwork(factory) == []


@pytest.mark.db
async def test_a_sync_started_meanwhile_is_refused(
    run: Run, db_engine: AsyncEngine, factory: async_sessionmaker
) -> None:
    async with db_engine.connect() as holder:
        await holder.execute(text("select pg_advisory_lock(:key)"), {"key": sync.SYNC_LOCK_KEY})
        with pytest.raises(SyncAlreadyRunningError, match="^Another library sync is running$"):
            await run(FakeRadarr([_radarr_movie()]))
        await holder.execute(text("select pg_advisory_unlock(:key)"), {"key": sync.SYNC_LOCK_KEY})
    assert await _movies(factory) == []


@pytest.mark.db
async def test_cancellation_between_phases_writes_nothing(
    run: Run, factory: async_sessionmaker
) -> None:
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(JobCancelledError):
        await run(FakeRadarr([_radarr_movie()]), cancel=cancel)
    assert await _movies(factory) == []


# ── The poster file name setting ──────────────────────────────────────────


async def _name_posters(factory: async_sessionmaker, pattern: str) -> None:
    from marquee.library import app_settings

    async with factory() as session:
        await app_settings.save(session, {"poster_file_name": pattern})


@pytest.mark.db
async def test_the_poster_is_the_file_the_setting_names(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    folder = library / "4K" / "Dune (2021)"
    (folder / "Dune (2021) - [Bluray-1080p].jpg").write_bytes(b"named after the movie file")
    await _name_posters(factory, "{filename}")
    radarr = FakeRadarr(
        [
            _radarr_movie(
                movieFile={"id": 11, "relativePath": "Dune (2021) - [Bluray-1080p].mkv", "size": 1}
            )
        ]
    )

    report = await run(radarr)

    assert (report.posters_found, report.posters_hashed) == (1, 1)
    (row,) = await _artwork(factory)
    assert row.file_name == "Dune (2021) - [Bluray-1080p].jpg"
    assert row.sha256 == hashlib.sha256(b"named after the movie file").hexdigest()


@pytest.mark.db
async def test_a_changed_name_leaves_the_old_file_alone_and_counts_it(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    poster = library / "4K" / "Dune (2021)" / "poster.jpg"
    before = poster.read_bytes()
    await run(FakeRadarr([_radarr_movie()]))
    await _name_posters(factory, "{filename}-poster")

    report = await run(FakeRadarr([_radarr_movie()]))

    assert (report.posters_removed, report.posters_other_name, report.posters_found) == (1, 1, 0)
    assert await _artwork(factory) == []
    assert poster.read_bytes() == before  # nothing on disk is touched

    # Once a file under the new name is there, it is the poster.
    (poster.parent / "Dune (2021)-poster.jpg").write_bytes(b"new name")
    report = await run(FakeRadarr([_radarr_movie()]))
    (row,) = await _artwork(factory)
    assert (report.posters_hashed, row.file_name) == (1, "Dune (2021)-poster.jpg")


@pytest.mark.db
async def test_a_poster_that_cannot_be_named_keeps_its_row(
    run: Run, factory: async_sessionmaker, library: Path
) -> None:
    await run(FakeRadarr([_radarr_movie()]))
    await _name_posters(factory, "{filename}")

    # Radarr lost the movie's file: {filename} has nothing to stand for.
    report = await run(FakeRadarr([_radarr_movie(hasFile=False)]))

    assert (report.posters_unnamed, report.posters_removed) == (1, 0)
    (row,) = await _artwork(factory)
    assert row.file_name == "poster.jpg"
