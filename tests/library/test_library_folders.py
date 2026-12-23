"""The library folders resolver: the environment's pairs with the page's mappings on top,
otherwise the page's saved pairs, otherwise none; what a save refuses, by row; and the
worker's writability row."""

from __future__ import annotations

import logging
import os
from pathlib import Path, PurePosixPath

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import settings
from marquee.db.models import AppSetting
from marquee.fs.paths import NOT_SET, FoldersNotSetError, PathMappingError, RootMapping
from marquee.library import library_folders
from marquee.library.library_folders import (
    FolderRefusedError,
    FoldersError,
    check_pairs,
    combine,
    inside_roots,
)


@pytest.fixture
def no_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Neither variable set, and a data folder of the test's own."""
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [])
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(settings, "DATA_DIR", data)
    return data


def _folder(tmp_path: Path, name: str) -> Path:
    folder = tmp_path / name
    folder.mkdir(parents=True)
    return folder


# ── Checking a save ────────────────────────────────────────────────────────


def test_good_pairs_pass_in_order(tmp_path: Path, no_environment: Path) -> None:
    one, two = _folder(tmp_path, "movies/4K"), _folder(tmp_path, "movies/1080p")
    pairs = check_pairs([("/radarr/4K", str(one)), ("/radarr/1080p", str(two))])
    assert pairs == (
        RootMapping(PurePosixPath("/radarr/4K"), one),
        RootMapping(PurePosixPath("/radarr/1080p"), two),
    )


@pytest.mark.parametrize(
    ("radarr", "reason"),
    [
        ("radarr/movies", "Row 2: Folder in Radarr is not an absolute path."),
        ("", "Row 2: Folder in Radarr is not an absolute path."),
        ("/radarr/../etc", "Row 2: Folder in Radarr contains '..'."),
        ("/radarr/\0movies", "Row 2: Folder in Radarr contains a null byte."),
        ("/radarr/4K", "Row 2: Folder in Radarr appears twice."),
        ("/radarr/4K/", "Row 2: Folder in Radarr appears twice."),
    ],
)
def test_a_radarr_side_is_refused_by_row(
    tmp_path: Path, no_environment: Path, radarr: str, reason: str
) -> None:
    good = _folder(tmp_path, "movies")
    with pytest.raises(FolderRefusedError) as refused:
        check_pairs([("/radarr/4K", str(good)), (radarr, str(good))])
    assert str(refused.value) == reason
    assert (refused.value.row, refused.value.side) == (2, "radarr")


def test_a_local_side_is_refused_by_row(tmp_path: Path, no_environment: Path) -> None:
    file = tmp_path / "a-file"
    file.write_text("x")
    cases = {
        "movies": "is not an absolute path.",
        str(tmp_path / ".." / "movies"): "contains '..'.",
        "/": "cannot be the filesystem root.",
        str(tmp_path / "gone"): "does not exist on this machine.",
        str(file): "is not a folder.",
        str(no_environment): "is inside the data folder.",
        str(_folder(no_environment, "runs")): "is inside the data folder.",
        str(tmp_path): "contains the data folder.",
        "/movies\0": "contains a null byte.",
    }
    for local, reason in cases.items():
        with pytest.raises(FolderRefusedError) as refused:
            check_pairs([("/radarr/movies", local)])
        assert str(refused.value) == f"Row 1: Folder in Marquee {reason}", local
        assert refused.value.side == "local"


def test_too_many_pairs_are_refused(tmp_path: Path, no_environment: Path) -> None:
    good = str(_folder(tmp_path, "movies"))
    with pytest.raises(FoldersError, match="Library folders: 50 maximum"):
        check_pairs([(f"/radarr/{i}", good) for i in range(51)])


# ── Resolving ─────────────────────────────────────────────────────────────


@pytest.mark.db
async def test_none_then_saved_then_the_environment_wins(
    db_session: AsyncSession,
    tmp_path: Path,
    no_environment: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folders = await library_folders.resolve(db_session)
    assert (folders.source, folders.pairs, folders.is_set) == ("none", (), False)
    with pytest.raises(FoldersNotSetError, match=f"^{NOT_SET}$"):
        await library_folders.mapper(db_session)
    assert await library_folders.mapper_or_none(db_session) is None
    assert await library_folders.local_roots(db_session) == ()

    saved = _folder(tmp_path, "saved")
    pairs = check_pairs([("/radarr/movies", str(saved))])
    folders = await library_folders.save(db_session, pairs)
    assert (folders.source, folders.pairs) == ("settings", pairs)
    mapper = await library_folders.mapper(db_session)
    assert mapper.source == "settings"
    assert mapper.to_local("/radarr/movies/Heat (1995)") == saved / "Heat (1995)"
    assert mapper.boundary_roots() == {"movies0": saved}
    assert await library_folders.local_roots(db_session) == (saved,)
    (row,) = await db_session.scalars(select(AppSetting).where(AppSetting.key == "library_folders"))
    assert row.value == [{"radarr": "/radarr/movies", "local": str(saved)}]

    # MOVIE_ROOTS in the environment wins over the saved library folders. A save then
    # stores mappings on top of it, in a row of their own (see the tests below).
    env = _folder(tmp_path, "env")
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [env])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [PurePosixPath("/data/movies")])
    folders = await library_folders.resolve(db_session)
    assert folders.source == "environment"
    assert folders.pairs == (RootMapping(PurePosixPath("/data/movies"), env),)
    assert (await library_folders.mapper(db_session)).source == "environment"


@pytest.mark.db
async def test_the_environments_mistake_raises_as_it_always_has(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [tmp_path / "a", tmp_path / "b"])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [PurePosixPath("/same")] * 2)
    with pytest.raises(PathMappingError):
        await library_folders.resolve(db_session)
    assert await library_folders.mapper_or_none(db_session) is None


@pytest.mark.db
async def test_a_save_replaces_every_pair_at_once(
    db_session: AsyncSession, tmp_path: Path, no_environment: Path
) -> None:
    one, two = _folder(tmp_path, "one"), _folder(tmp_path, "two")
    await library_folders.save(db_session, check_pairs([("/r/one", str(one))]))
    await library_folders.save(db_session, check_pairs([("/r/two", str(two))]))
    assert await library_folders.stored(db_session) == (RootMapping(PurePosixPath("/r/two"), two),)
    await library_folders.save(db_session, ())
    assert (await library_folders.resolve(db_session)).source == "none"


# ── The worker's writability row ──────────────────────────────────────────


@pytest.mark.db
async def test_the_health_row_says_not_set(db_session: AsyncSession, no_environment: Path) -> None:
    row = await library_folders.health_row(db_session)
    assert row == {"name": "Library folders", "status": "FAIL", "detail": NOT_SET, "folders": []}


@pytest.mark.db
async def test_the_health_row_judges_each_folder_without_writing(
    db_session: AsyncSession,
    tmp_path: Path,
    no_environment: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    open_folder, closed = _folder(tmp_path, "open"), _folder(tmp_path, "closed")
    await library_folders.save(
        db_session, check_pairs([("/r/open", str(open_folder)), ("/r/closed", str(closed))])
    )
    closed.chmod(0o555)
    try:
        if os.access(closed, os.W_OK):
            pytest.skip("this user can write in a read-only folder (root)")
        before = sorted(p.name for p in tmp_path.rglob("*"))
        row = await library_folders.health_row(db_session)
        assert sorted(p.name for p in tmp_path.rglob("*")) == before
        assert row["status"] == "WARN"
        assert row["folders"] == [
            {"local": str(open_folder), "writable": True, "blocker": None},
            {
                "local": str(closed),
                "writable": False,
                "blocker": f"its permission bits do not let user {os.geteuid()} write",
            },
        ]
        monkeypatch.setattr(settings, "MARQUEE_ENVIRONMENT", "production")
        assert (await library_folders.health_row(db_session))["status"] == "FAIL"
    finally:
        closed.chmod(0o755)
    assert (await library_folders.health_row(db_session))["status"] == "PASS"


# ── The environment's pairs with the page's mappings on top ───────────────


def _pair(remote: str, local: str | Path) -> RootMapping:
    return RootMapping(PurePosixPath(remote), Path(local))


ENVIRONMENT = (_pair("/radarr-side/movies", "/lib/Movies"),)
ROOTS = (Path("/lib/Movies"),)


def test_a_mapping_for_the_same_radarr_folder_replaces_the_environments_pair() -> None:
    folders = combine(ENVIRONMENT, (_pair("/radarr-side/movies", "/lib/Movies/All"),), ROOTS)
    assert folders.source == "environment"
    assert folders.pairs == (_pair("/radarr-side/movies", "/lib/Movies/All"),)
    assert folders.environment == ENVIRONMENT and folders.ignored == ()
    assert folders.mapper().to_local("/radarr-side/movies/Heat (1995)") == Path(
        "/lib/Movies/All/Heat (1995)"
    )
    assert folders.origin_of("/radarr-side/movies/4K") == "page"
    assert folders.environment_local("/radarr-side/movies/4K") == Path("/lib/Movies/4K")


def test_a_more_specific_mapping_wins_and_the_rest_keeps_the_environments_pair() -> None:
    uhd = _pair("/radarr-side/movies/4K", "/lib/Movies/UHD")
    folders = combine(ENVIRONMENT, (uhd,), ROOTS)
    assert folders.pairs == (*ENVIRONMENT, uhd)
    assert folders.mappings == (uhd,)
    mapper = folders.mapper()
    assert mapper.to_local("/radarr-side/movies/4K/Dune (2021)") == Path(
        "/lib/Movies/UHD/Dune (2021)"
    )
    assert mapper.to_local("/radarr-side/movies/1080p/Heat (1995)") == Path(
        "/lib/Movies/1080p/Heat (1995)"
    )
    # The mapping's folder sits inside the environment's: both are boundary roots.
    assert mapper.boundary_roots() == {
        "movies0": Path("/lib/Movies"),
        "movies1": Path("/lib/Movies/UHD"),
    }
    assert (
        folders.origin_of("/radarr-side/movies/4K"),
        folders.origin_of("/radarr-side/movies/1080p"),
    ) == (
        "page",
        "environment",
    )
    assert folders.origin_of("/elsewhere") is None
    assert folders.local_roots == (Path("/lib/Movies"), Path("/lib/Movies/UHD"))


def test_a_mapping_outside_movie_roots_is_ignored() -> None:
    outside = _pair("/radarr-side/movies/4K", "/lib/Movies2/UHD")
    folders = combine(ENVIRONMENT, (outside,), ROOTS)
    assert folders.pairs == ENVIRONMENT
    assert (folders.mappings, folders.ignored) == ((), (outside,))
    assert folders.origin_of("/radarr-side/movies/4K") == "environment"


def test_a_second_mapping_for_one_radarr_folder_is_dropped() -> None:
    first, second = _pair("/r/4K", "/lib/Movies/A"), _pair("/r/4K", "/lib/Movies/B")
    folders = combine(ENVIRONMENT, (first, second), ROOTS)
    assert folders.mappings == (first,)
    folders.mapper()  # no "names it twice"


@pytest.mark.parametrize(
    ("local", "inside"),
    [
        ("/movies", True),
        ("/movies/4K", True),
        ("/movies/", True),
        ("/movies2", False),
        ("/movies2/4K", False),
        ("/mov", False),
        ("/movies/../etc", False),
        ("movies/4K", False),
    ],
)
def test_inside_movie_roots_is_judged_by_whole_components(local: str, inside: bool) -> None:
    assert inside_roots(Path(local), [Path("/movies")]) is inside


def test_the_environments_folder_for_a_root_it_does_not_cover_is_none() -> None:
    folders = combine(ENVIRONMENT, (), ROOTS)
    assert folders.environment_local("/elsewhere/movies") is None
    settings_mode = library_folders.Folders("settings", ENVIRONMENT)
    assert settings_mode.environment_local("/radarr-side/movies") is None
    assert settings_mode.origin_of("/radarr-side/movies/4K") == "page"


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_environment: Path) -> Path:
    """MOVIE_ROOTS set to a library of the test's own, paired with ``/radarr-side/movies``."""
    library = _folder(tmp_path, "library")
    for name in ("4K", "UHD", "1080p"):
        (library / name).mkdir()
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [library])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [PurePosixPath("/radarr-side/movies")])
    return library


def test_a_mapping_inside_movie_roots_passes_the_save_checks(
    tmp_path: Path, environment: Path
) -> None:
    pairs = check_pairs([("/radarr-side/movies/4K", str(environment / "UHD"))])
    assert pairs == (_pair("/radarr-side/movies/4K", environment / "UHD"),)
    assert check_pairs([("/radarr-side/movies", str(environment))]) == (
        _pair("/radarr-side/movies", environment),
    )


def test_a_mapping_outside_movie_roots_is_refused_by_row(tmp_path: Path, environment: Path) -> None:
    sibling = _folder(tmp_path, "library2")
    with pytest.raises(FolderRefusedError) as refused:
        check_pairs(
            [("/radarr-side/movies/4K", str(environment / "UHD")), ("/radarr-side/x", str(sibling))]
        )
    assert str(refused.value) == "Row 2: Folder in Marquee is outside MOVIE_ROOTS."


def test_a_symbolic_link_cannot_lead_out_of_movie_roots(tmp_path: Path, environment: Path) -> None:
    outside = _folder(tmp_path, "elsewhere")
    (environment / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(FolderRefusedError) as refused:
        check_pairs([("/radarr-side/movies/4K", str(environment / "escape"))])
    assert str(refused.value) == "Row 1: Folder in Marquee is outside MOVIE_ROOTS."


def test_without_the_environment_any_folder_passes(tmp_path: Path, no_environment: Path) -> None:
    anywhere = _folder(tmp_path, "anywhere")
    assert check_pairs([("/r", str(anywhere))]) == (_pair("/r", anywhere),)


async def _row(session: AsyncSession, key: str) -> object:
    return await session.scalar(select(AppSetting.value).where(AppSetting.key == key))


@pytest.mark.db
async def test_a_save_under_the_environment_stores_mappings_in_their_own_row(
    db_session: AsyncSession, tmp_path: Path, environment: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The library folders a Compose container saved: never read or written here.
    seeded = [{"radarr": "/data/movies", "local": "/media/movies"}]
    db_session.add(AppSetting(key="library_folders", value=seeded))
    await db_session.commit()

    folders = await library_folders.save(
        db_session,
        check_pairs(
            [
                ("/radarr-side/movies/4K", str(environment / "UHD")),
                # The same as the environment's pairs already say: not stored.
                ("/radarr-side/movies/1080p", str(environment / "1080p")),
            ]
        ),
    )
    uhd = _pair("/radarr-side/movies/4K", environment / "UHD")
    assert folders.source == "environment"
    assert folders.mappings == (uhd,)
    assert await _row(db_session, "library_folder_mappings") == [
        {"radarr": "/radarr-side/movies/4K", "local": str(environment / "UHD")}
    ]
    assert await _row(db_session, "library_folders") == seeded
    mapper = await library_folders.mapper(db_session)
    assert (
        mapper.to_local("/radarr-side/movies/4K/Dune (2021)") == environment / "UHD" / "Dune (2021)"
    )
    assert mapper.to_local("/radarr-side/movies/1080p/Heat (1995)") == (
        environment / "1080p" / "Heat (1995)"
    )
    # The environment's MOVIE_ROOTS still says where the library is.
    assert await library_folders.local_roots(db_session) == (environment,)

    # An empty save is stored as an empty list.
    await library_folders.save(db_session, ())
    assert await _row(db_session, "library_folder_mappings") == []
    assert (await library_folders.resolve(db_session)).pairs == (
        _pair("/radarr-side/movies", environment),
    )
    assert await _row(db_session, "library_folders") == seeded

    # Without the environment the mappings row is never read.
    await library_folders.save(db_session, (uhd,))
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [])
    folders = await library_folders.resolve(db_session)
    assert (folders.source, folders.pairs) == (
        "settings",
        (_pair("/data/movies", "/media/movies"),),
    )


@pytest.mark.db
async def test_a_save_under_the_environment_refuses_a_folder_outside_it(
    db_session: AsyncSession, tmp_path: Path, environment: Path
) -> None:
    with pytest.raises(FolderRefusedError, match="^Row 1: Folder in Marquee is outside"):
        await library_folders.save(db_session, (_pair("/radarr-side/movies/4K", tmp_path / "x"),))
    assert await _row(db_session, "library_folder_mappings") is None


@pytest.mark.db
async def test_a_mapping_left_outside_movie_roots_is_ignored_and_logged_without_its_path(
    db_session: AsyncSession,
    tmp_path: Path,
    environment: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    db_session.add(
        AppSetting(
            key="library_folder_mappings",
            value=[{"radarr": "/radarr-side/movies/4K", "local": "/secret/place/UHD"}],
        )
    )
    await db_session.commit()
    with caplog.at_level(logging.WARNING, logger="marquee.library.library_folders"):
        folders = await library_folders.resolve(db_session)
    assert folders.ignored == (_pair("/radarr-side/movies/4K", "/secret/place/UHD"),)
    assert folders.pairs == (_pair("/radarr-side/movies", environment),)
    (record,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "1 library folder mappings not used" in record.getMessage()
    assert "/secret" not in record.getMessage()
