"""The library folders resolver: the environment's pairs win, otherwise the page's saved
pairs, otherwise none; what a save refuses, by row; and the worker's writability row."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import settings
from marquee.db.models import AppSetting
from marquee.fs.paths import NOT_SET, FoldersNotSetError, PathMappingError, RootMapping
from marquee.library import library_folders
from marquee.library.library_folders import FolderRefusedError, FoldersError, check_pairs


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
    with pytest.raises(FoldersError, match="At most 50"):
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

    # MOVIE_ROOTS in the environment wins, and the page can no longer save.
    env = _folder(tmp_path, "env")
    monkeypatch.setattr(settings, "MOVIE_ROOTS", [env])
    monkeypatch.setattr(settings, "RADARR_MOVIE_ROOTS", [PurePosixPath("/data/movies")])
    folders = await library_folders.resolve(db_session)
    assert folders.source == "environment"
    assert folders.pairs == (RootMapping(PurePosixPath("/data/movies"), env),)
    assert (await library_folders.mapper(db_session)).source == "environment"
    with pytest.raises(library_folders.FromEnvironmentError, match="MOVIE_ROOTS"):
        await library_folders.save(db_session, pairs)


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
