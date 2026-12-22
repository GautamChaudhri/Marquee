"""The Library folders card's report, detection, and folder picker. Everything only looks:
a test checks that nothing was written where it matters."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import settings
from marquee.db.models import Movie
from marquee.fs.paths import PathMapper, RootMapping
from marquee.library import connections, folder_report, library_folders
from marquee.library.folder_report import browse, count_found, detect_folders, movies_by_root

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


@pytest.fixture
def data(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [])
    folder = tmp_path / "data"
    (folder / "secrets").mkdir(parents=True)
    monkeypatch.setattr(settings, "DATA_DIR", folder)
    return folder


def _snapshot(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def _library(base: Path, titles: list[str]) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    for title in titles:
        (base / title).mkdir(parents=True)
    return base


# ── Pure parts ────────────────────────────────────────────────────────────


def test_each_movie_goes_under_its_most_specific_root() -> None:
    found = movies_by_root(
        ["/m", "/m/4K", "/other"],
        ["/m/4K/A (2001)", "/m/1080p/B (2002)", "/m/C (2003)", "/elsewhere/D (2004)", "/m"],
    )
    assert found == {
        "/m": ["/m/1080p/B (2002)", "/m/C (2003)"],
        "/m/4K": ["/m/4K/A (2001)"],
        "/other": [],
    }


def test_count_found_lists_each_parent_once(tmp_path: Path) -> None:
    local = _library(tmp_path / "4K", ["A (2001)", "B (2002)"])
    (local / "C (2003)").write_text("a file, not a folder")
    mapper = PathMapper([RootMapping(PurePosixPath("/r/4K"), local)])
    paths = ["/r/4K/A (2001)", "/r/4K/B (2002)", "/r/4K/C (2003)", "/r/4K/D (2004)"]
    assert count_found(mapper, paths, deadline=float("inf")) == 2
    assert count_found(mapper, paths, deadline=0.0) is None  # out of time: not counted


def test_state_of_each_kind_of_folder(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("x")
    (tmp_path / "closed").mkdir(mode=0o000)
    try:
        assert folder_report.state_of(tmp_path) == "found"
        assert folder_report.state_of(tmp_path / "gone") == "not_found"
        assert folder_report.state_of(tmp_path / "file") == "not_a_folder"
        assert folder_report.state_of(tmp_path / "closed") in ("unreadable", "found")
    finally:
        (tmp_path / "closed").chmod(0o755)


# ── Detection ─────────────────────────────────────────────────────────────


def _sample(*titles: str) -> list[PurePosixPath]:
    return [PurePosixPath(title) for title in titles]


def test_detection_finds_the_folder_holding_most_of_the_sample(tmp_path: Path, data: Path) -> None:
    disk = tmp_path / "disk"
    _library(disk / "mnt" / "share" / "Movies" / "4K", ["A (2001)", "B (2002)", "C (2003)"])
    _library(disk / "mnt" / "share" / "Movies" / "1080p", ["D (2004)", "E (2005)"])
    _library(disk / "decoy", ["A (2001)"])  # one of three is not most of them
    _library(disk / ".hidden" / "4K", ["A (2001)", "B (2002)", "C (2003)"])
    before = _snapshot(disk)
    found = detect_folders(
        {
            "/data/movies/4K": _sample("A (2001)", "B (2002)", "C (2003)"),
            "/data/movies/1080p": _sample("D (2004)", "E (2005)"),
            "/data/movies/none": _sample("Z (2026)"),
        },
        data,
        start=disk,
    )
    assert found.proposals == {
        "/data/movies/4K": str(disk / "mnt" / "share" / "Movies" / "4K"),
        "/data/movies/1080p": str(disk / "mnt" / "share" / "Movies" / "1080p"),
        "/data/movies/none": None,
    }
    assert found.complete is True
    assert _snapshot(disk) == before


def test_detection_takes_the_same_path_first(tmp_path: Path, data: Path) -> None:
    local = _library(tmp_path / "same", ["A (2001)", "B (2002)"])
    found = detect_folders({str(local): _sample("A (2001)", "B (2002)")}, data, start=tmp_path)
    assert found.proposals == {str(local): str(local)}


def test_detection_needs_most_of_the_sample(tmp_path: Path, data: Path) -> None:
    disk = tmp_path / "disk"
    _library(disk / "x" / "4K", ["A", "B", "C", "D"])  # 4 of 5 = 80%: enough
    _library(disk / "y" / "4K", ["A", "B", "C"])  # 3 of 5: not enough
    found = detect_folders({"/r/4K": _sample("A", "B", "C", "D", "E")}, data, start=disk)
    assert found.proposals == {"/r/4K": str(disk / "x" / "4K")}


def test_detection_stops_at_its_depth_and_skips_the_data_folder(tmp_path: Path, data: Path) -> None:
    disk = tmp_path / "disk"
    _library(disk / "1" / "2" / "3" / "4" / "5" / "4K", ["A", "B"])
    found = detect_folders({"/r/4K": _sample("A", "B")}, data, start=disk)
    assert found.proposals == {"/r/4K": None}
    _library(data / "runs", ["A", "B"])
    found = detect_folders({"/r/4K": _sample("A", "B")}, data, start=tmp_path)
    assert found.proposals == {"/r/4K": None}


def test_detection_ends_early_when_out_of_time(tmp_path: Path, data: Path) -> None:
    _library(tmp_path / "x" / "4K", ["A", "B"])
    found = detect_folders({"/r/4K": _sample("A", "B")}, data, start=tmp_path, limit_s=-1)
    assert found.complete is False and found.proposals == {"/r/4K": None}


# ── The folder picker ─────────────────────────────────────────────────────


def test_browse_lists_visible_folders_only(tmp_path: Path, data: Path) -> None:
    _library(tmp_path, ["b-movies", "A-movies", ".hidden"])
    (tmp_path / "file.txt").write_text("x")
    listing = browse(str(tmp_path))
    assert listing.error is None and listing.parent == str(tmp_path.parent)
    assert [name for name, _ in listing.children] == ["A-movies", "b-movies", "data"]
    assert dict(listing.children)["data"] == str(tmp_path / "data")
    # The data folder's secrets are never listed.
    assert [name for name, _ in browse(str(data)).children] == []


def test_browse_says_why_it_cannot_list(tmp_path: Path, data: Path) -> None:
    (tmp_path / "file").write_text("x")
    assert browse("relative/path").error == "not_absolute"
    assert browse("").error == "not_absolute"
    assert browse("/a\0b").error == "not_absolute"
    assert browse(str(tmp_path / "gone")).error == "not_found"
    assert browse(str(tmp_path / "file")).error == "not_a_folder"
    closed = tmp_path / "closed"
    closed.mkdir(mode=0o000)
    try:
        assert browse(str(closed)).error in ("permission_denied", None)
    finally:
        closed.chmod(0o755)
    assert browse("/").parent is None


# ── The report ────────────────────────────────────────────────────────────


def _movie(radarr_id: int, radarr_path: str, **values: object) -> Movie:
    title = radarr_path.rsplit("/", 1)[-1]
    defaults: dict[str, object] = {
        "radarr_id": radarr_id,
        "title": title,
        "sort_title": title.lower(),
        "radarr_path": radarr_path,
        "has_file": True,
        "genres": [],
        "last_seen_at": NOW,
    }
    return Movie(**{**defaults, **values})


@pytest.fixture
def radarr_roots(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    answer: dict[str, object] = {"roots": ["/data/movies/4K", "/data/movies/1080p"], "note": None}

    async def fake(session: AsyncSession) -> tuple[list[str] | None, str | None]:
        return answer["roots"], answer["note"]  # type: ignore[return-value]

    monkeypatch.setattr(folder_report, "radarr_root_folders", fake)
    return answer


@pytest.mark.db
async def test_the_report_counts_found_folders_per_root(
    db_session: AsyncSession, tmp_path: Path, data: Path, radarr_roots: dict[str, object]
) -> None:
    four_k = _library(tmp_path / "share" / "4K", ["A (2001)", "B (2002)"])
    elsewhere = _library(tmp_path / "old", [])
    db_session.add_all(
        [
            _movie(1, "/data/movies/4K/A (2001)"),
            _movie(2, "/data/movies/4K/B (2002)"),
            _movie(3, "/data/movies/4K/C (2003)"),
            _movie(4, "/data/movies/4K/Wanted (2026)", has_file=False),
            _movie(5, "/data/movies/1080p/D (2004)"),
        ]
    )
    await db_session.commit()
    await library_folders.save(
        db_session,
        library_folders.check_pairs(
            [("/data/movies/4K", str(four_k)), ("/gone/movies", str(elsewhere))]
        ),
    )
    before = _snapshot(tmp_path / "share")

    found = await folder_report.report(db_session)
    assert found.folders.source == "settings"
    assert found.roots is not None
    by_root = {item.radarr: item for item in found.roots}
    four = by_root["/data/movies/4K"]
    assert (four.local, four.state, four.movies_found, four.movies_total) == (four_k, "found", 2, 3)
    assert four.writable is True
    ten = by_root["/data/movies/1080p"]
    assert (ten.local, ten.state, ten.movies_found, ten.movies_total) == (None, "not_set", None, 1)
    assert found.unreported == [RootMapping(PurePosixPath("/gone/movies"), elsewhere)]
    assert found.example == ("/data/movies/4K/A (2001)", four_k / "A (2001)")
    assert _snapshot(tmp_path / "share") == before


@pytest.mark.db
async def test_a_read_only_root_folder_under_a_mapped_parent_reads_not_writable(
    db_session: AsyncSession, tmp_path: Path, data: Path, radarr_roots: dict[str, object]
) -> None:
    """One pair maps the parent of both root folders, as setup's own example does: each root
    folder is judged itself, not looked up under the folder that was mapped."""
    library = _library(tmp_path / "library", ["4K", "1080p"])
    await library_folders.save(
        db_session, library_folders.check_pairs([("/data/movies", str(library))])
    )
    (library / "4K").chmod(0o555)
    try:
        found = await folder_report.report(db_session)
    finally:
        (library / "4K").chmod(0o755)
    assert found.roots is not None
    assert {item.radarr: item.writable for item in found.roots} == {
        "/data/movies/4K": False,
        "/data/movies/1080p": True,
    }


@pytest.mark.db
async def test_a_folder_that_holds_none_of_the_root_folders_is_refused(
    db_session: AsyncSession, tmp_path: Path, data: Path, radarr_roots: dict[str, object]
) -> None:
    wrong = _library(tmp_path / "wrong", ["Music"])
    right = _library(tmp_path / "right", ["4K"])
    other = _library(tmp_path / "other", [])

    async def refused(*pairs: tuple[str, Path]) -> str | None:
        checked = library_folders.check_pairs([(radarr, str(local)) for radarr, local in pairs])
        try:
            await folder_report.refuse_misplaced(db_session, checked)
        except library_folders.FolderRefusedError as exc:
            return str(exc)
        return None

    assert await refused(("/data/movies", wrong)) == (
        "Row 1: Folder in Marquee holds none of Radarr's root folders (4K, 1080p)."
    )
    # One of the two is there: the library is this one, and the card says what is missing.
    assert await refused(("/data/movies", right)) is None
    # A pair Radarr reports nothing under, and a root folder mapped by itself, are fine.
    assert await refused(("/elsewhere", other), ("/data/movies/4K", other)) is None
    # The root folders a more specific pair answers for are not looked for in this one.
    assert (
        await refused(
            ("/data/movies/4K", other), ("/data/movies/1080p", other), ("/data/movies", wrong)
        )
        is None
    )
    radarr_roots.update(roots=None, note="Radarr did not answer.")
    assert await refused(("/data/movies", wrong)) is None


@pytest.mark.db
async def test_without_radarr_the_report_has_the_pairs_and_a_note(
    db_session: AsyncSession, tmp_path: Path, data: Path, radarr_roots: dict[str, object]
) -> None:
    radarr_roots.update(roots=None, note="Radarr did not answer. Showing the saved folders only.")
    found = await folder_report.report(db_session)
    assert (found.roots, found.radarr_note) == (None, radarr_roots["note"])
    assert found.folders.source == "none" and found.example is None


@pytest.mark.db
async def test_a_missing_folder_reads_not_found(
    db_session: AsyncSession, tmp_path: Path, data: Path, radarr_roots: dict[str, object]
) -> None:
    gone = _library(tmp_path / "gone", [])
    await library_folders.save(
        db_session, library_folders.check_pairs([("/data/movies/4K", str(gone))])
    )
    gone.rmdir()
    found = await folder_report.report(db_session)
    assert found.roots is not None
    assert [(r.radarr, r.state) for r in found.roots] == [
        ("/data/movies/4K", "not_found"),
        ("/data/movies/1080p", "not_set"),
    ]


@pytest.mark.db
async def test_detect_proposes_for_open_roots_only(
    db_session: AsyncSession,
    tmp_path: Path,
    data: Path,
    radarr_roots: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    four_k = _library(tmp_path / "share" / "4K", ["A (2001)"])
    _library(tmp_path / "share" / "1080p", ["D (2004)", "E (2005)"])
    db_session.add_all(
        [
            _movie(1, "/data/movies/4K/A (2001)"),
            _movie(5, "/data/movies/1080p/D (2004)"),
            _movie(6, "/data/movies/1080p/E (2005)"),
        ]
    )
    await db_session.commit()
    await library_folders.save(
        db_session, library_folders.check_pairs([("/data/movies/4K", str(four_k))])
    )
    walked = folder_report.detect_folders

    def from_tmp(samples, data_dir, within=()):  # noqa: ANN001, ANN202
        assert set(samples) == {"/data/movies/1080p"}
        assert within == ()
        return walked(samples, data_dir, start=tmp_path)

    monkeypatch.setattr(folder_report, "detect_folders", from_tmp)
    detection, note = await folder_report.detect(db_session)
    assert note is None and detection is not None
    assert detection.proposals == {"/data/movies/1080p": str(tmp_path / "share" / "1080p")}
    # Nothing was saved.
    assert await library_folders.stored(db_session) == (
        RootMapping(PurePosixPath("/data/movies/4K"), four_k),
    )


@pytest.mark.db
async def test_detect_before_the_first_sync_samples_radarrs_own_list(
    db_session: AsyncSession,
    tmp_path: Path,
    data: Path,
    radarr_roots: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fresh installation chooses its library folders before its first sync (the sync needs
    them), so the database holds no movies yet: the sample is the movies Radarr reports."""
    _library(tmp_path / "share" / "4K", ["A (2001)", "B (2002)"])
    _library(tmp_path / "share" / "1080p", ["D (2004)"])

    async def from_radarr(session: AsyncSession) -> list[str]:
        return [
            "/data/movies/4K/A (2001)",
            "/data/movies/4K/B (2002)",
            "/data/movies/1080p/D (2004)",
        ]

    monkeypatch.setattr(folder_report, "radarr_movie_paths", from_radarr)
    walked = folder_report.detect_folders

    def from_tmp(samples, data_dir, within=()):  # noqa: ANN001, ANN202
        return walked(samples, data_dir, start=tmp_path)

    monkeypatch.setattr(folder_report, "detect_folders", from_tmp)
    detection, note = await folder_report.detect(db_session)
    assert note is None and detection is not None
    assert detection.proposals == {
        "/data/movies/4K": str(tmp_path / "share" / "4K"),
        "/data/movies/1080p": str(tmp_path / "share" / "1080p"),
    }


@pytest.mark.db
async def test_radarrs_movie_list_gives_the_folders_with_a_file(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers: list[object] = [
        [
            {"path": "/data/movies/4K/A (2001)", "hasFile": True},
            {"path": "/data/movies/4K/Wanted (2026)", "hasFile": False},
            {"path": "", "hasFile": True},
            {"hasFile": True},
            "not a movie",
        ]
    ]

    class FakeClient:
        async def connect(self) -> None:
            pass

        async def disconnect(self) -> None:
            pass

        async def get_movies(self) -> object:
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

    async def client(session: AsyncSession) -> FakeClient:
        return FakeClient()

    monkeypatch.setattr(folder_report, "_radarr_client", client)
    assert await folder_report.radarr_movie_paths(db_session) == ["/data/movies/4K/A (2001)"]
    answers.append(OSError("no route"))
    assert await folder_report.radarr_movie_paths(db_session) == []

    async def not_set(session: AsyncSession) -> FakeClient:
        raise connections.NotSetError("Radarr is not set")

    monkeypatch.setattr(folder_report, "_radarr_client", not_set)
    assert await folder_report.radarr_movie_paths(db_session) == []


# ── Under the environment ─────────────────────────────────────────────────


def test_detection_inside_movie_roots_searches_only_there(tmp_path: Path, data: Path) -> None:
    library = _library(tmp_path / "library", [])
    inside = _library(library / "Movies" / "UHD", ["A (2001)", "B (2002)"])
    # The same movies outside MOVIE_ROOTS, shallower than the folder inside: never proposed.
    _library(tmp_path / "copy", ["A (2001)", "B (2002)"])
    samples = {"/radarr/4K": [PurePosixPath("A (2001)"), PurePosixPath("B (2002)")]}
    assert detect_folders(samples, data, start=tmp_path).proposals == {
        "/radarr/4K": str(tmp_path / "copy")
    }
    assert detect_folders(samples, data, start=tmp_path, within=[library]).proposals == {
        "/radarr/4K": str(inside)
    }
    # A MOVIE_ROOTS folder is a candidate itself.
    assert detect_folders(samples, data, within=[inside]).proposals == {"/radarr/4K": str(inside)}


def test_detection_inside_movie_roots_skips_the_same_path_outside_them(
    tmp_path: Path, data: Path
) -> None:
    same = _library(tmp_path / "radarr" / "4K", ["A (2001)"])
    library = _library(tmp_path / "library", [])
    samples = {str(same): [PurePosixPath("A (2001)")]}
    assert detect_folders(samples, data, within=[library]).proposals == {str(same): None}


@pytest.mark.db
async def test_under_the_environment_each_root_says_where_its_folder_comes_from(
    db_session: AsyncSession,
    tmp_path: Path,
    data: Path,
    radarr_roots: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    library = _library(tmp_path / "library", ["1080p"])
    uhd = _library(library / "UHD", ["A (2001)"])
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [library])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [PurePosixPath("/data/movies")])
    db_session.add(_movie(1, "/data/movies/4K/A (2001)"))
    await db_session.commit()
    await library_folders.save(
        db_session,
        library_folders.check_pairs(
            [("/data/movies/4K", str(uhd)), ("/data/movies/old", str(library / "1080p"))]
        ),
    )
    found = await folder_report.report(db_session)
    assert found.folders.source == "environment"
    assert found.roots is not None
    by_root = {item.radarr: item for item in found.roots}
    four = by_root["/data/movies/4K"]
    assert (four.local, four.origin, four.environment_local) == (uhd, "page", library / "4K")
    assert (four.state, four.movies_found) == ("found", 1)
    ten = by_root["/data/movies/1080p"]
    assert (ten.local, ten.origin, ten.environment_local) == (
        library / "1080p",
        "environment",
        library / "1080p",
    )
    # Only the page's mappings are offered for removal, never the environment's pair.
    assert found.unreported == [RootMapping(PurePosixPath("/data/movies/old"), library / "1080p")]
    assert found.example == ("/data/movies/4K/A (2001)", uhd / "A (2001)")


@pytest.mark.db
async def test_detect_under_the_environment_searches_movie_roots_only(
    db_session: AsyncSession,
    tmp_path: Path,
    data: Path,
    radarr_roots: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    library = _library(tmp_path / "library", [])
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [library])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [PurePosixPath("/data/movies")])
    seen: dict[str, object] = {}
    walked = folder_report.detect_folders

    def spy(samples, data_dir, within=()):  # noqa: ANN001, ANN202
        seen["within"] = within
        return walked(samples, data_dir, within=within)

    monkeypatch.setattr(folder_report, "detect_folders", spy)
    detection, note = await folder_report.detect(db_session)
    assert note is None and detection is not None
    assert seen["within"] == (library,)
